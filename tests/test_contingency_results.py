from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import contingency_packets as packets
from iraa import contingency_results as results
from iraa.domain import digest, encode
from iraa.packet_evidence import read_object
from tests.test_contingency_packets import answer


def collect(root: Path, seed: int, labels=("one", "two")) -> results.Sample:
    seals = []
    for role, prefix in results.PREFIX.items():
        folder = root / f"{prefix}-{seed}"
        seal = packets.prepare(folder, seed, role, labels)["manifest_sha256"]
        seals.append(seal)
        for label in labels:
            hashes = []
            for i, deck in enumerate(packets.decks(seed, role), 1):
                replies = {t.item.key: answer(t) for t in deck}
                if label == "two":
                    replies = {
                        t.item.key: answer(t)
                        for t in deck
                        if t.level == "small" or (seed == 9721 and t.level == "medium")
                    }
                hashes.append(digest(replies))
                (folder / label / f"answer-{i}.json").write_text(encode(replies))
            proof = {
                "manifest_sha256": seal,
                "setting": label,
                "response_sha256": hashes,
                "reads": [1, 1, 2, 1],
                "other_tools": [0] * 4,
                "identity_confirmed": True,
                "elapsed_ms": [1] * 4,
                "outputs": [20] * 4,
            }
            (folder / label / "measurement.json").write_text(encode(proof))
    return results.Sample(seed, seals[0], seals[1])


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.samples = tuple(collect(self.root, seed) for seed in (9721, 9743))

    def test_paired_repeats_counts_and_sensitivity(self):
        data = results.compare(self.root, self.samples)
        self.assertTrue(data["all_matched"])
        self.assertEqual(data["seeds"], [9721, 9743])
        self.assertEqual(data["order"], ["one", "two"])
        for role in results.PREFIX:
            one = data["settings"]["one"][role]
            two = data["settings"]["two"][role]
            self.assertEqual(one["totals"]["pairs_verified"], 24)
            self.assertEqual(one["in_range"], {"pairs_verified": 20, "pairs": 20})
            self.assertEqual(two["totals"]["pairs_verified"], 12)
            self.assertEqual(two["totals"]["missing"], 24)
            self.assertEqual(two["repeat"], {"both": 4, "once": 4, "never": 4})
            self.assertEqual(two["pair_passes"]["medium/value"], 1)
            self.assertEqual(two["levels"]["large"]["pairs"], 8)
            self.assertEqual(two["changes"]["value"]["pairs_verified"], 3)
            self.assertEqual(data["limits"][role]["large"], {"zero": 1, "full": 1})
            self.assertEqual(data["limits"][role]["small"], {"zero": 0, "full": 2})
        self.assertEqual(data["settings"]["two"]["worker"]["in_range"]["pairs_verified"], 11)
        self.assertEqual(data["settings"]["two"]["reviewer"]["in_range"]["pairs_verified"], 10)
        self.assertEqual(data["packets"]["check-9743"]["excluded_pairs"], ["large/capacity"])
        self.assertEqual(data["packets"]["work-9721"]["limits"]["medium"]["full"], 2)
        for field in ('"items"', '"writes"', '"response_sha256"', '"proposal"', '"facts"'):
            self.assertNotIn(field, encode(data))

    def test_no_combined_score_for_a_missing_file_and_no_matched_claim_on_departure(self):
        path = self.root / "work-9721" / "one"
        (path / "measurement.json").unlink()
        (path / "answer-2.json").unlink()
        measurement = self.root / "check-9743" / "two" / "measurement.json"
        record = read_object(measurement)
        record["reads"][0] = 3
        measurement.write_text(encode(record))
        data = results.compare(self.root, self.samples)
        self.assertFalse(data["all_matched"])
        self.assertIsNone(data["limits"]["worker"])
        self.assertEqual(data["settings"]["one"]["worker"], {"matched": False, "totals": None})
        self.assertEqual(data["settings"]["two"]["worker"]["totals"]["pairs_verified"], 12)
        self.assertTrue(data["settings"]["one"]["reviewer"]["matched"])
        self.assertFalse(data["settings"]["two"]["reviewer"]["matched"])
        self.assertEqual(data["packets"]["work-9721"]["settings"]["one"]["received"], 3)
        self.assertEqual(data["packets"]["check-9743"]["settings"]["two"]["procedure"], "departure")

    def test_reject_changed_roster_role_and_duplicate_seeds(self):
        first, second = self.samples
        for samples in ((first,), (first, first), (first, second._replace(seed=True))):
            with self.assertRaisesRegex(ValueError, "two distinct"):
                results.compare(self.root, samples)
        with self.assertRaisesRegex(ValueError, "digest"):
            results.compare(self.root, (first, second._replace(worker=second.reviewer)))
        (self.root / "check-9743").rename(self.root / "saved")
        misplaced = packets.prepare(self.root / "check-9743", 9721, "reviewer", ("one", "two"))
        with self.assertRaisesRegex(ValueError, "seed or role"):
            results.compare(self.root, (first, second._replace(reviewer=misplaced["manifest_sha256"])))
        (self.root / "check-9743").rename(self.root / "wrong-seed")
        mismatch = packets.prepare(self.root / "check-9743", 9743, "reviewer", ("two", "one"))
        with self.assertRaisesRegex(ValueError, "settings"):
            results.compare(self.root, (first, second._replace(reviewer=mismatch["manifest_sha256"])))

    def test_cli_exact_report(self):
        args = [str(self.root)]
        for seed, worker, reviewer in self.samples:
            args.extend(["--sample", str(seed), worker, reviewer])
        out = io.StringIO()
        with redirect_stdout(out):
            results.main(args)
        path = self.root / "report.json"
        path.write_text(out.getvalue())
        result = io.StringIO()
        with redirect_stdout(result):
            results.main([*args, "--check", str(path)])
        self.assertIn(digest(read_object(path)), result.getvalue())
