import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa.evidence import records, run_pending
from iraa.plan import Design, freeze, load
from iraa.transport import Output, ProviderError
from tests.test_trial import MODEL, OTHER


def infer(q, ms):
    return Output(
        {
            "write": '{"writes":[{"key":"operator","value":"<"}]}',
            "report": '{"status":"done","reason":"none"}',
            "review": '{"verdict":"accept","advice":"done"}',
        }[q.stage],
        100,
        15,
        "stop",
    )


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "run"
        self.design = Design((MODEL,), split="development", workflows=("boundary",))
        self.plan = freeze(self.root, self.design)
        self.progress = Mock()
        self.resolve = Mock(return_value=MODEL)

    def run_some(self, backend=infer, limit=None):
        return run_pending(self.plan, backend, self.resolve, self.progress, limit)

    def test_precommitted_denominators_and_order(self):
        self.assertEqual(self.plan, load(self.root))
        self.assertEqual(len(list(records(self.plan))), 8)
        self.assertEqual(self.run_some(limit=3), 3)
        statuses = [r.status for r in records(self.plan)]
        self.assertEqual(statuses, ["finished"] * 3 + ["missing"] * 5)
        self.assertEqual(self.run_some(), 5)
        self.assertEqual(self.run_some(), 0)
        for record in records(load(self.root)):
            assert record.capture is not None
            self.assertEqual(record.capture.submissions[-1].state["operator"], ["<"])
        with self.assertRaises(FileExistsError):
            freeze(self.root, self.design)

    def test_denominator_has_all_cells(self):
        design = replace(self.design, workers=(MODEL, OTHER), seeds=(1, 7, 23), repeats=2)
        trials = design.schedule()
        self.assertEqual(len(trials), 2 * 2 * 3 * 2 * 4)
        self.assertEqual(len({(t.worker, t.case.id, t.mode, t.replicate) for t in trials}), len(trials))
        self.assertEqual([t.case.id for t in trials[:48]], [t.case.id for t in trials[48:]])
        for args in ({"seeds": (1, 1)}, {"modes": ()}, {"workers": (MODEL, MODEL)}, {"repeats": 0}):
            with self.assertRaises(ValueError):
                replace(design, **args)

    def test_rejects_manifest_drift_and_changed_model(self):
        self.resolve.return_value = replace(MODEL, sha256="d" * 64)
        backend = Mock()
        with self.assertRaisesRegex(ValueError, "model changed"):
            self.run_some(backend)
        backend.assert_not_called()
        path = self.root / "plan.json"
        data = json.loads(path.read_text())
        data["manifest"]["planned"] = 1
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            load(self.root)

    def test_interrupted_reservation_never_runs_again(self):
        with self.assertRaises(RuntimeError):
            self.run_some(Mock(side_effect=RuntimeError("crashed after dispatch")))
        path = self.plan.file(0)
        header = path.read_bytes()
        self.assertEqual(self.run_some(), 7)
        self.assertEqual(path.read_bytes(), header)
        self.assertEqual(next(records(self.plan)).status, "interrupted")

    def test_provider_failure_is_not_agent_output(self):
        with self.assertRaises(ProviderError):
            self.run_some(Mock(side_effect=ProviderError("sensitive error")))
        self.assertNotIn("sensitive", self.plan.file(0).read_text())
        self.assertEqual(next(records(self.plan)).status, "provider_error")
        self.assertEqual(self.run_some(), 7)

    def test_a_timeout_counts_against_budget(self):
        self.run_some(Mock(side_effect=TimeoutError), 1)
        r = next(records(self.plan))
        self.assertEqual(r.status, "budget")
        assert r.capture is not None
        self.assertEqual(r.capture.usage.calls, 1)

    def test_tampered_transcript_or_forged_outcome_is_refused(self):
        self.run_some(limit=1)
        path = self.plan.file(0)
        source = path.read_text()
        for kind in ("elapsed", "answer", "request", "extra", "end"):
            rows = [json.loads(line) for line in source.splitlines()]
            if kind == "elapsed":
                rows[1]["turn"]["elapsed_ms"] += 1
            if kind == "answer":
                rows[1]["turn"]["output"]["text"] = '{"writes":[]}'
            if kind == "request":
                rows[1]["turn"]["request_sha256"] = "0" * 64
            if kind == "extra":
                rows.insert(-1, rows[1])
            if kind == "end":
                rows[-1]["capture"]["submissions"][0]["state"]["operator"] = ["<="]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                next(records(self.plan))

    def test_extras_and_symlinks_are_rejected(self):
        self.plan.file(0).symlink_to(self.root / "plan.json")
        with self.assertRaises(ValueError):
            self.run_some()
        with self.assertRaises(ValueError):
            list(records(self.plan))

    def test_swapping_records_fails_closed(self):
        self.run_some(limit=2)
        self.plan.file(0).write_bytes(self.plan.file(1).read_bytes())
        with self.assertRaisesRegex(ValueError, "order"):
            next(records(self.plan))
