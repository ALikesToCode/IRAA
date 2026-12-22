import json
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import release_packets as packets
from iraa import release_results as results
from iraa.domain import digest, encode
from iraa.release_cases import CHANGES, EXTRA_REVIEWS, cases


class ReleaseResultTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "study"

    def start(self, seeds=(1, 2, 3)):
        self.spec = results.Design(("candidate",), seeds)
        self.plan = results.prepare(self.root, self.spec)
        return digest(self.plan)

    def answer(self, seed, role="worker", missed=(), receipt=True):
        packet = results._folder(self.root, seed, role)
        out = packet / "candidate"
        hashes = []
        for number, deck in enumerate(packets._decks(cases(seed, role), role), 1):
            answers = {}
            for item in deck:
                c = item.case
                if c.workflow.split("-")[-1] in missed and c.variant == 0:
                    continue
                answers[item.key] = {
                    "writes": [asdict(w) for w in c.alternatives[0]],
                    "status": "done",
                    "reason": "none",
                }
            (out / f"answer-{number}.json").write_text(encode(answers))
            hashes.append(digest(answers))
        if receipt:
            meta = {
                "manifest_sha256": self.plan["packets"][packet.name],
                "response_sha256": hashes,
                "setting": "candidate",
                "reads": [1, 1],
                "identity_confirmed": True,
                "other_tools": [0, 0],
                "outputs": [45, 55],
                "elapsed_ms": [1200, 1300],
            }
            (out / "measurement.json").write_text(encode(meta))
        return out

    def test_counts_separate_seeds_for_same_change_and_roles(self):
        key = self.start()
        for seed, missed in enumerate((("author", "previous"), ("author",), ()), 1):
            self.answer(seed, missed=missed)
            self.answer(seed, "reviewer")
        table = results.analyze(self.root, key)["settings"]["candidate"]
        work = table["worker"]
        self.assertTrue(work["strict"])
        self.assertEqual(work["graded_pairs"], 18)
        self.assertEqual(work["answers"]["pairs_verified"], 15)
        self.assertEqual(work["answers"]["missing"], 3)
        self.assertEqual(work["answers"]["gate_matches"], 330)
        self.assertEqual(work["repeated_miss"], ["author"])
        self.assertEqual(work["repeated_pass"], [k for k in CHANGES if k not in ("author", "previous")])
        self.assertEqual(work["packets"][0]["elapsed_ms"], 2500)
        self.assertEqual(table["reviewer"]["answers"]["pairs_verified"], 24)
        self.assertEqual(table["reviewer"]["repeated_pass"], list(CHANGES + EXTRA_REVIEWS))
        for key in ("writes", "value_raw", "thread_id", "childRunId", "prompt", "items", "proposal"):
            self.assertNotIn(f'"{key}":', encode(table))
        self.assertNotIn(str(self.root), encode(table))

    def test_unavailable_packets_hold_the_score_and_unknown_process_holds_the_screen(self):
        key = self.start()
        self.answer(1)
        self.answer(2, receipt=False)
        third = self.root / "desk-3" / "candidate"
        (third / "answer-1.json").write_text("{}")
        row = results.analyze(self.root, key)["settings"]["candidate"]["worker"]
        self.assertIsNone(row["answers"])
        self.assertIsNone(row["credit_by_change"])
        self.assertEqual((row["graded_pairs"], row["assigned_pairs"]), (12, 18))
        self.assertEqual(row["packets"][-1]["received"], 1)
        self.answer(3)
        row = results.analyze(self.root, key)["settings"]["candidate"]["worker"]
        self.assertFalse(row["strict"])
        self.assertIsNone(row["repeated_pass"])
        self.assertEqual(row["answers"]["pairs_verified"], 18)
        self.assertEqual(row["packets"][1]["procedure"], "unrecorded")

    def test_receipt_and_study_binding(self):
        key = self.start((8,))
        directory = self.answer(8)
        receipt = directory / "measurement.json"
        data = json.loads(receipt.read_bytes())
        for update in ({"reads": [1, 2]}, {"other_tools": [0, 1]}, {"identity_confirmed": False}):
            receipt.write_text(encode(data | update))
            row = results.analyze(self.root, key)["settings"]["candidate"]["worker"]
            self.assertFalse(row["strict"])
            self.assertEqual(row["packets"][0]["procedure"], "departure")
            self.assertEqual(row["answers"]["pairs_verified"], 6)
        for update in (
            {"reads": [1, True]},
            {"outputs": [12, -1]},
            {"setting": "another"},
            {"unknown": 1},
            {"manifest_sha256": "a" * 64},
            {"response_sha256": data["response_sha256"][::-1]},
        ):
            receipt.write_text(encode(data | update))
            with self.assertRaises(ValueError):
                results.analyze(self.root, key)
        receipt.write_text(encode(data))
        (directory / "answer-1.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "different work"):
            results.analyze(self.root, key)
        with self.assertRaisesRegex(ValueError, "unexpected study"):
            results.analyze(self.root, "0" * 64)
        with self.assertRaises(FileExistsError):
            results.prepare(self.root, self.spec)

    def test_no_duplicate_settings_or_path_aliases(self):
        for names in ((), ("one", "One"), ("../x",), ("a.json",), ("/tmp",), ("manifest.json",)):
            with self.assertRaises(ValueError):
                results.Design(names, (2,))
        for seeds in ((), (1, 1), (False,)):
            with self.assertRaises(ValueError):
                results.Design(("one",), seeds)
        key = self.start((4,))
        (self.root / "desk-review-4" / "a.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed packet"):
            results.analyze(self.root, key)
