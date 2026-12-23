import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan, policies, study, transfer, transfer_results
from iraa.domain import encode
from iraa.transport import ProviderError
from tests.test_evidence import infer
from tests.test_transfer import WORKFLOWS, resolve
from tests.test_trial import MODEL, OTHER


class TransferResultsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        self.folder = self.root / "field"
        original = plan.freeze(self.work, plan.Design((MODEL, OTHER), modes=("single",), workflows=WORKFLOWS))
        self.progress = Mock()
        evidence.run_pending(original, infer, resolve, self.progress)
        self.test_plan = transfer.freeze(self.folder, original, (101,))

    def test_replay_separates_costs_checks_exposure_and_keeps_trials_private(self):
        study.complete(self.test_plan, infer, resolve, self.progress)
        data = transfer_results.compare(self.folder, self.work, (101,))
        self.assertEqual(data["choices"], policies.choose(data["training"]))
        self.assertEqual(data["measurement_usage"]["calls"], 80)
        self.assertEqual(data["openings"]["assigned"], 20)
        self.assertEqual(sum(data["openings"]["seen_in_prior"].values()), 20)
        self.assertEqual(len(data["contrasts"]), 6)
        for rule, picks in data["choices"].items():
            selected = [
                data["models"][picks[skill]]["jobs"][job] for job, skill in data["job_skills"].items()
            ]
            self.assertEqual(data["rules"][rule]["usage"]["calls"], 40)
            for key in (
                "pairs",
                "pairs_verified",
                "verified_changes",
                "verified_stops",
                "false_done",
                "damaged",
            ):
                self.assertEqual(data["rules"][rule][key], sum(job[key] for job in selected))
        raw = encode(data)
        for private in ("submissions", "trials", "alternatives", "writes", "transcript"):
            self.assertNotIn(f'"{private}"', raw)
        self.assertNotIn(str(self.root), raw)
        result = self.root / "aggregate.json"
        result.write_text(raw + "\n")
        args = [str(self.folder), str(self.work), "--prior-seed", "101", "--check", str(result)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(transfer_results.main(args), 0)
            result.write_text(raw)
            self.assertEqual(transfer_results.main(args), 2)
        (self.folder / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed output"):
            transfer_results.compare(self.folder, self.work)

    def test_pending_evidence_is_never_filled_and_provider_gaps_withhold_comparisons(self):
        with self.assertRaisesRegex(ValueError, "trials missing"):
            transfer_results.compare(self.folder, self.work)
        self.assertEqual(len(list((self.folder / "trials").iterdir())), 0)
        with self.assertRaises(ProviderError):
            transfer.run_pending(
                self.test_plan, Mock(side_effect=ProviderError("down")), resolve, self.progress
            )
        study.complete(self.test_plan, infer, resolve, self.progress)
        data = transfer_results.compare(self.folder, self.work)
        self.assertEqual((data["planned"], data["ungraded"]), (40, 1))
        self.assertFalse({"rules", "contrasts", "models"} & data.keys())
        with self.assertRaisesRegex(ValueError, "expected a transfer"):
            transfer_results.compare(self.work, self.folder)

    def test_equal_totals_can_hide_a_different_set_of_pairs(self):
        trials = [
            {"model": name, "family": "job", "seed": seed, "variant": v, "verified": v == 0 or seed == good}
            for name, good in (("a", 2), ("b", 1))
            for seed in (1, 2)
            for v in (0, 1)
        ]
        marked = transfer_results._pairs(trials)
        self.assertEqual({k for k, passed in marked.items() if passed}, {("a", "job", 2), ("b", "job", 1)})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            transfer_results._pairs(trials[:-1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            transfer_results._pairs(trials + trials[:1])
