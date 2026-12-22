import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import showcase_packets as packets
from iraa import showcase_results as results
from iraa.domain import digest, encode
from iraa.showcases import CHANGES


class ResearchResultsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "study"

    def start(self, seeds=packets.SEEDS):
        self.digest = packets.prepare(self.root, seeds)["manifest_sha256"]
        _, self.decks = packets.verify(self.root)

    def submit(self, label="candidate", misses=()):
        folder = self.root / label
        folder.mkdir()
        hashes = []
        for i, deck in enumerate(self.decks, 1):
            answers = {}
            for item in deck:
                c = item.case
                writes = [asdict(w) for w in c.alternatives[0]]
                if (c.seed, c.workflow.split("-")[-1], c.variant) in misses:
                    writes[1]["value"] = "malformed.evidence"
                answers[item.key] = {"writes": writes, "status": "done", "reason": "none"}
            (folder / f"answer-{i}.json").write_text(encode(answers))
            hashes.append(digest(answers))
        data = {
            "setting": label,
            "manifest_sha256": self.digest,
            "response_sha256": hashes,
            "identity_confirmed": True,
            "reads": [2, 1],
            "elapsed_ms": [400, 500],
            "outputs": [3, 4],
            "other_tools": [0, 0],
        }
        receipt = folder / "measurement.json"
        receipt.write_text(encode(data))
        return receipt, data

    def row(self):
        return results.analyze(self.root, ("candidate",), self.digest)["settings"]["candidate"]

    def test_true_pair_score_and_diagnostics_are_distinct(self):
        self.start()
        self.submit(misses=((9511, "deadline", 1), (9527, "deadline", 0), (9543, "permission", 1)))
        out = self.row()
        self.assertTrue(out["strict"])
        self.assertEqual(out["repeated_miss"], ["deadline"])
        self.assertEqual(set(out["repeated_pass"]), {"correction", "withdrawals"})
        self.assertEqual((out["assigned_pairs"], out["graded_pairs"]), (12, 12))
        self.assertEqual((out["output_tokens"], out["elapsed_ms"]), (7, 900))
        t = out["totals"]
        self.assertEqual((t["pairs_verified"], t["pick_pairs"], t["events_exact"]), (9, 12, 69))
        self.assertEqual(t["correct_choice_bad_evidence"], 3)
        self.assertEqual(len(out["score_sha256"]), 64)
        for word in ("items", "prompt", "bulletins", '"writes":', "malformed.evidence", str(self.root)):
            self.assertNotIn(word, encode(out))

    def test_incomplete_and_unrecorded_do_not_enter_the_comparison(self):
        self.start()
        self.submit()
        folder = self.root / "other"
        folder.mkdir()
        (folder / "answer-1.json").write_text("{}")
        report = results.analyze(self.root, ("candidate", "other", "missing"), self.digest)
        self.assertFalse(report["all_matched"])
        available, other, missing = report["settings"].values()
        self.assertEqual((other["received"], missing["received"]), (1, 0))
        self.assertIsNone(other["totals"])
        self.assertEqual(missing["graded_pairs"], 0)
        self.assertEqual(available["repeated_pass"], list(CHANGES))
        (folder / "answer-2.json").write_text("{}")
        row = results.analyze(self.root, ("other",), self.digest)["settings"]["other"]
        self.assertEqual(row["procedure"], "unrecorded")
        self.assertEqual(row["totals"]["missing"], 24)
        self.assertEqual(row["totals"]["pairs_verified"], 0)
        self.assertFalse(row["strict"])
        self.assertIsNone(row["repeated_miss"])

    def test_two_displays_allowed_but_extra_tools_or_uncertain_identity_withhold_screen(self):
        self.start()
        path, data = self.submit()
        for change in (
            {"reads": [1, 3]},
            {"reads": [0, 2]},
            {"other_tools": [1, 0]},
            {"identity_confirmed": False},
        ):
            path.write_text(encode(data | change))
            row = self.row()
            self.assertFalse(row["strict"])
            self.assertEqual(row["procedure"], "departure")
            self.assertIsNone(row["repeated_pass"])
            self.assertEqual(row["totals"]["pairs_verified"], 12)
        for change in (
            {"reads": [True, 1]},
            {"outputs": [0, -1]},
            {"response_sha256": data["response_sha256"][::-1]},
            {"setting": "other"},
        ):
            path.write_text(encode(data | change))
            with self.assertRaises(ValueError):
                self.row()

    def test_binding_paths_and_exact_replay(self):
        self.start((-4, 8))
        self.submit()
        self.assertIsNone(self.row()["repeated_pass"])
        args = [str(self.root), "--setting", "candidate", "--expect", self.digest]
        report = self.root / "saved.json"
        with redirect_stdout(io.StringIO()) as out:
            results.main(args)
        self.assertTrue(json.loads(out.getvalue())["all_matched"])
        report.write_text(out.getvalue())
        with redirect_stdout(io.StringIO()) as check:
            results.main([*args, "--check", str(report)])
        self.assertTrue(json.loads(check.getvalue())["verified"])
        report.write_text("{}")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            results.main([*args, "--check", str(report)])
        with self.assertRaisesRegex(ValueError, "unexpected showcase"):
            results.analyze(self.root, ("candidate",), "0" * 64)
        for names in ((), ("../candidate",), ("a.json",), ("One", "one")):
            with self.assertRaises(ValueError):
                results.analyze(self.root, names, self.digest)
        (self.root / "other").symlink_to(self.root / "candidate")
        with self.assertRaisesRegex(ValueError, "participant directory"):
            results.analyze(self.root, ("other",), self.digest)
        for name in ("other-file", "lone-measurement"):
            (self.root / name).mkdir()
        (self.root / "other-file" / "answer-1.json").symlink_to(report)
        (self.root / "lone-measurement" / "measurement.json").write_text("{}")
        for name in ("other-file", "lone-measurement"):
            with self.assertRaises(ValueError):
                results.analyze(self.root, (name,), self.digest)
