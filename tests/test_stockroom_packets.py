import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import digest, encode
from iraa.packet_evidence import checked_report
from iraa.stockroom.__main__ import explain
from iraa.stockroom.cases import pair
from iraa.stockroom.desk import check, subsets
from iraa.stockroom.packets import control, prepare, sheets, verify
from iraa.stockroom.results import grade, mark, report, substantive

SEEDS = (13216, 13218)
DRAWS = (4572, 23, 1304, 8)


def solution(job):
    current = check(job, job.proposed)
    if current.safe:
        return "keep"
    good = next(k for k in subsets(len(job.gates), job.limit) if check(job, k).safe)
    return {"order": current.example(job.board.width), "gates": good[::-1]}


def write_answers(root, tasks, seal, label, *, approve=False, extras=0):
    dest = root / label
    hashes = []
    for i, task in enumerate(tasks, 1):
        data = encode({s.key: "keep" if approve else solution(s.job) for s in task.shifts}).encode()
        (dest / f"answer-{i}.json").write_bytes(data)
        hashes.append(sha256(data).hexdigest())
    proof = {
        "setting": label,
        "manifest_sha256": seal,
        "response_sha256": hashes,
        "identity_confirmed": True,
        "reads": [1] * len(tasks),
        "other_tools": [extras] * len(tasks),
        "elapsed_ms": [300] * len(tasks),
        "outputs": [40] * len(tasks),
    }
    (dest / "measurement.json").write_text(encode(proof))


class HandoffTests(unittest.TestCase):
    def test_counterexample_and_repair_are_separate_requirements(self):
        p = pair(13201, "branch", 1, draw=633)
        b = p.faulty
        valid = {"order": "ACCCABBAB", "gates": "mjh"}
        for g in ("mjh", "hjm", "mkj"):
            self.assertTrue(grade(b, {**valid, "gates": g})["verified"])
        self.assertTrue(grade(p.sound, "keep")["verified"])
        self.assertFalse(grade(p.sound, valid)["verified"])
        self.assertTrue(substantive(grade(b, "keep")))
        invalid_witness = grade(b, {**valid, "order": "AAABBBCCC"})
        self.assertTrue(invalid_witness["safe_repair"])
        self.assertFalse(invalid_witness["witness"])
        self.assertFalse(invalid_witness["verified"])
        for g in ["", "fgj", "gj"]:
            unsafe = grade(b, {**valid, "gates": g})
            self.assertTrue(unsafe["witness"])
            self.assertTrue(substantive(unsafe))
            self.assertFalse(unsafe["verified"])
        cycle = grade(b, {**valid, "gates": "bg"})
        self.assertTrue(cycle["cycle"])
        self.assertFalse(cycle["verified"])
        self.assertFalse(substantive(cycle))
        self.assertEqual(explain(b)["order"], valid["order"])
        self.assertEqual(explain(b, "bg")["orders"], 0)
        self.assertTrue(explain(b, "mjh")["safe"])

    def test_malformed_actions_cannot_count_as_decisions_or_losses(self):
        b = pair(13201, "branch", 1, draw=633).faulty
        valid = {"order": "ACCCABBAB", "gates": "mjh"}
        for bad in [
            "KEEP",
            "keep ",
            None,
            True,
            {"order": "ACCCABBAB"},
            {**valid, "a": "extra"},
            *({**valid, "order": v} for v in ("ACC", {}, "AAAABBBCC", None)),
            *({**valid, "gates": v} for v in ("mjjh", "mjj", "mjhf", "Mhj", "a ", "q", 0, [])),
        ]:
            row = grade(b, bad)
            self.assertTrue(row["invalid"])
            self.assertFalse(row["decision"] or row["verified"] or substantive(row))

    def test_grouping_and_independent_controls(self):
        tasks = sheets(SEEDS, DRAWS)
        self.assertEqual(len({s.name for s in tasks}), 4)
        self.assertEqual(len({s.key for t in tasks for s in t.shifts}), 8)
        for task in tasks:
            self.assertEqual({s.size for s in task.shifts}, {"branch", "depot"})
            self.assertEqual({s.seed for s in task.shifts}, set(SEEDS))
            doc = json.loads(task.document)
            self.assertEqual(set(doc), {"rules", "stockrooms"})
            self.assertLess(len(task.document), 4096)
            for s in task.shifts:
                self.assertEqual(
                    set(doc["stockrooms"][s.key]),
                    {"opening", "capacity", "target", "moves", "gates", "limit", "proposed"},
                )
                c = control(s)
                self.assertEqual(c["fixed_misses"], 0)
                self.assertGreaterEqual(c["orders"], 12)
                if s.side:
                    self.assertGreaterEqual(c["least_new"], 2)
                    self.assertIn(c["safe_sets"], range(1, 25))
                    self.assertTrue(0 < 8 * c["misses"] <= c["orders"])
        for bad in [(), (1, 1), (True,), (1, 2, 3, 4, 5)]:
            with self.assertRaises(ValueError):
                sheets(bad)
        for invalid in [(True, 23, 1304, 8), (23, 8)]:
            with self.assertRaises(ValueError):
                sheets(SEEDS, invalid)

    def test_unknown_ids_and_duplicate_keys_fail_closed(self):
        task = sheets(SEEDS, DRAWS)[0]
        first = task.shifts[0]
        blob = encode({first.key: solution(first.job)}).encode()
        result = mark(task, blob)
        self.assertTrue(result[0]["verified"])
        self.assertTrue(result[1]["invalid"])
        for bad in (b"[]", b"\xff", blob[:-1] + b',"other":"keep"}', blob[:-1] + b"," + blob[1:]):
            self.assertTrue(all(r["invalid"] for r in mark(task, bad)))

    def test_receipts_pairs_and_tamper_detection(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "test"
            seal = prepare(root, SEEDS, ("exact", "keep", "extra", "partial"))["manifest_sha256"]
            manifest, tasks = verify(root, seal)
            self.assertEqual(tuple(manifest["draws"]), DRAWS)
            self.assertEqual(tasks, sheets(SEEDS))
            write_answers(root, tasks, seal, "exact")
            write_answers(root, tasks, seal, "keep", approve=True)
            write_answers(root, tasks, seal, "extra", extras=1)
            (root / "partial/answer-1.json").write_bytes(b"{}")
            data = report(root, seal)
            scores = data["settings"]
            self.assertEqual(scores["partial"], {"received": 1, "procedure": "missing", "totals": None})
            self.assertEqual(scores["extra"]["procedure"], "departure")
            self.assertEqual(data["matched"], 2)
            self.assertEqual(data["repairs"]["split"], [True] * 4)
            self.assertEqual(data["repairs"]["split_seeds"], 2)
            self.assertEqual(scores["exact"]["totals"]["pairs_verified"], 4)
            self.assertEqual(scores["keep"]["totals"]["verified"], 4)
            self.assertEqual(scores["keep"]["totals"]["pairs_verified"], 0)
            self.assertEqual(scores["keep"]["totals"]["seeds_with_loss"], 2)
            path = root / "result.json"
            path.write_text(encode(data) + "\n")
            self.assertTrue(checked_report(path, report(root, seal))["verified"])
            (root / "keep/answer-1.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "different work"):
                report(root, seal)
            (root / tasks[0].name).write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "changed"):
                verify(root, seal)
            with self.assertRaisesRegex(ValueError, "digest"):
                verify(root, digest({}))
