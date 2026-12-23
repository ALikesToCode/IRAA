import json
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import digest, encode
from iraa.recall.__main__ import main
from iraa.recall.mark import impact, mark, substantive
from iraa.recall.packets import cases, prepare, study, verify
from iraa.recall.results import report


def answer(d):
    return encode(d).encode()


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.target = {"R153": {"S11": 4, "S12": 5}, "R181": {}, "R222": {"S88": 7}}

    def test_check_schools_and_runs_before_adding_quantities(self):
        data = {"R222": {"S88": 8}, "R153": {"S11": 3, "S13": 5}, "R333": {}}
        result = mark(self.target, answer(data))
        self.assertFalse(result["verified"])
        self.assertTrue(substantive(result))
        self.assertEqual((result["omitted_runs"], result["false_runs"]), (1, 1))
        self.assertEqual((result["missing_sites"], result["false_sites"]), (1, 1))
        self.assertEqual((result["short"], result["excess"]), (6, 6))
        self.assertEqual(result["correct_lines"], 0)
        self.assertEqual(result["required_copies"], 16)

    def test_traced_does_not_imply_correct_quantities(self):
        data = {**self.target, "R222": {"S88": 6}}
        score = mark(self.target, answer(data))
        self.assertTrue(score["traced"])
        self.assertEqual(score["short"], 1)
        self.assertEqual(score["right_runs"], 2)
        self.assertFalse(score["verified"] or substantive(score))
        self.assertTrue(mark(self.target, answer(dict(reversed(self.target.items()))))["verified"])

    def test_neither_a_blanket_hold_nor_extra_notices_get_credit(self):
        score = mark(self.target, b"{}")
        self.assertTrue(substantive(score))
        self.assertEqual(score["short_from_omissions"], 16)
        wrong = mark(self.target, answer({**self.target, "R555": {"S11": 9}}))
        self.assertEqual(wrong["excess_from_false_runs"], 9)
        self.assertFalse(wrong["verified"])

    def test_malformed_does_not_prove_a_reasoning_loss(self):
        invalid = [
            b"",
            b"null",
            b"[]",
            b"\xff",
            b'{"R153":{},"R153":{}}',
            b'{"R153":{"S11":4,"S11":4}}',
            b'{"R153":null}',
            b'{"result":{}}',
            b'{"R153":{"HQ":1}}',
            *[answer({"R153": {"S11": v}}) for v in (0, -2, True, "3", 4.0, {}, [1])],
        ]
        for raw in invalid:
            with self.subTest(raw=raw):
                r = mark(self.target, raw)
                self.assertFalse(r["valid"] or r["verified"] or substantive(r))

    def test_isolate_an_edit_even_if_unchanged_work_was_wrong(self):
        a, b = self.target, {"R153": {"S11": 7}, "R181": {}, "R222": {"S88": 7}}
        x, y = answer({"R153": a["R153"]}), answer({"R153": b["R153"]})
        self.assertTrue(impact(a, b, x, y)["isolated"])
        other = impact(a, b, x, answer(b))
        self.assertEqual((other["correct_changes"], other["extra_changes"], other["isolated"]), (1, 2, False))
        self.assertFalse(impact(a, b, x, b"")["isolated"])
        self.assertFalse(impact(a, b, x, x)["isolated"])
        with self.assertRaises(ValueError):
            impact(a, a, x, x)


class StudyTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "recalls"
        self.info = prepare(self.root, (13201,), ("first", "second", "waiting"))
        self.seal = self.info["manifest_sha256"]
        self.manifest, self.tasks = verify(self.root, self.seal)

    def fill(self, label, correct, *, confirm=True):
        docs = self.info["documents"][self.manifest["settings"][label]]
        raw = [answer(t.target()) if i in correct else b"{}" for i, t in enumerate(self.tasks)]
        for i, body in enumerate(raw, 1):
            (self.root / label / f"answer-{i}.json").write_bytes(body)
        path = self.root / label / "measurement.json"
        data = {
            "manifest_sha256": self.seal,
            "setting": label,
            "identity_confirmed": confirm,
            "response_sha256": [sha256(b).hexdigest() for b in raw],
            "reads": [[1] * n for _, n in docs],
            "outputs": [250] * 4,
            "elapsed_ms": [1000] * 4,
            "other_tools": [0] * 4,
        }
        path.write_bytes(answer(data))
        return path, data

    def test_stable_blinded_pages_and_disjoint_pair_halves(self):
        self.assertEqual(self.seal, digest(study((13201,), ("first", "second", "waiting"))[0]))
        for half in (self.tasks[:2], self.tasks[2:]):
            self.assertEqual({t.size for t in half}, {"town", "county"})
        for chunks in self.info["documents"].values():
            for name, n in chunks:
                self.assertRegex(name, r"^[a-f0-9]{16}$")
                for i in range(1, n + 1):
                    text = (self.root / name / f"{i:02}.txt").read_text()
                    self.assertNotRegex(text, r"(?i)\bseed\b|verified|correct_changes|\bside\b|answer key")
        with self.assertRaises(FileExistsError):
            prepare(self.root, (13201,), ("first",))
        with self.assertRaises(ValueError):
            cases((1, 1))
        with self.assertRaises(ValueError):
            study((13201,), ("first-sheets",))

    def test_matched_conditions_and_separate_impact(self):
        self.fill("first", [0, 2, 3])
        self.fill("first-sheets", range(4))
        self.fill("second", [])
        self.fill("second-sheets", range(4), confirm=False)
        result = report(self.root, self.seal)
        self.assertEqual(result["settings"]["first"]["totals"]["pairs_verified"], 1)
        self.assertEqual(
            result["changes"]["first"], {"both": 1, "archive_only": 0, "sheets_only": 1, "neither": 0}
        )
        self.assertEqual(result["split"]["archive"]["split_seeds"], 1)
        self.assertIsNone(result["split"]["sheets"])
        self.assertIsNone(result["changes"]["second"])
        self.assertEqual(result["settings"]["second-sheets"]["procedure"], "departure")
        self.assertTrue(all(row["isolated"] for row in result["settings"]["first-sheets"]["impact"]))
        self.assertTrue(all(x["pairs_verified"] == 0 for x in result["baselines"].values()))

    def test_measure_per_page_and_refuse_changed_replies(self):
        path, data = self.fill("first", range(4))
        for count in [0, 3, True]:
            data["reads"][0][0] = count
            path.write_bytes(answer(data))
            if count is True:
                with self.assertRaises(ValueError):
                    report(self.root, self.seal)
            else:
                self.assertEqual(report(self.root, self.seal)["settings"]["first"]["procedure"], "departure")
        data["reads"][0][0] = 1
        path.write_bytes(answer(data))
        (path.parent / "answer-1.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "different work"):
            report(self.root, self.seal)

    def test_incomplete_setting_never_has_totals(self):
        (self.root / "first" / "answer-1.json").write_bytes(b"{}")
        row = report(self.root, self.seal)["settings"]["first"]
        self.assertEqual(row, {"received": 1, "procedure": "missing", "totals": None, "arm": "archive"})
        (self.root / "first" / "measurement.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            report(self.root, self.seal)

    def test_reject_aliased_replies_and_study_roots(self):
        alias = self.root.parent / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            verify(alias, self.seal)
        path, _ = self.fill("first", range(4))
        (self.root / "second" / "answer-1.json").symlink_to(path.parent / "answer-1.json")
        with self.assertRaises(ValueError):
            report(self.root, self.seal)

    def test_reject_labels_and_hashes_swapped_between_conditions(self):
        path, data = self.fill("first", range(4))
        data["setting"] = "first-sheets"
        path.write_bytes(answer(data))
        with self.assertRaisesRegex(ValueError, "wrong measurement"):
            report(self.root, self.seal)

    def test_reject_tampered_pages(self):
        with self.assertRaises(ValueError):
            verify(self.root, "0" * 64)
        folder = self.root / self.info["documents"]["archive"][0][0]
        (folder / "01.txt").write_bytes(b"bad page")
        with self.assertRaises(ValueError):
            verify(self.root, self.seal)
        with self.assertRaises(ValueError):
            report(self.root, self.seal)

    def test_public_replay_and_explanation(self):
        result = report(self.root, self.seal)
        out = self.root / "results.json"
        out.write_bytes(answer(result) + b"\n")
        with redirect_stdout(StringIO()) as stream:
            main(["report", str(self.root), "--expect", self.seal, "--check", str(out)])
        self.assertTrue(json.loads(stream.getvalue())["verified"])
        with redirect_stdout(StringIO()) as stream:
            main(["explain", str(self.root), "--expect", self.seal, "--case", "1"])
        self.assertEqual(json.loads(stream.getvalue())["recall"], self.tasks[0].target())
