import io
import json
import tempfile
import unittest
from collections import Counter
from contextlib import chdir, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import checklist, collection, grant, grant_audit, review_study
from iraa import checklist_study as study
from iraa.domain import digest, encode
from iraa.grant_budget import Budget
from iraa.review_scores import Decision
from iraa.transport import Output, ProviderError
from tests.test_grant import response
from tests.test_trial import ACCEPT


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(root))
        self.root = root / "review"
        self.model = grant.resolve("gpt-6-luna@high")
        self.plan = study.freeze(self.root, (self.model,), (1301,))
        self.accept = Mock(return_value=Output(encode(ACCEPT), 221, 1600, "stop"))

    def decisions(self):
        return [
            Decision(i, self.model.label, item, "finished", "accept" if item.correct else "reject", None)
            for i, item in enumerate(self.plan.items)
        ]

    def test_conditions_are_matched_and_repeat_is_byte_identical(self):
        rows = self.decisions()
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({digest(checklist.source(r)) for r in rows}), 20)
        counters = Counter()
        for r in rows:
            prompt = r.proposal.request(self.model)
            self.assertEqual(prompt.token_limit, 4096)
            self.assertNotIn("correct", prompt.context)
            self.assertNotIn("condition", prompt.context)
            counters[prompt.signature] += 1
        self.assertEqual(Counter(counters.values()), {1: 60, 2: 20})
        for arm in checklist.ARMS:
            arm_rows = [r for r in rows if r.proposal.condition == arm]
            for r in arm_rows:
                self.assertEqual(
                    "calculations_from_source_records" in r.proposal.public,
                    arm in ("computed", "both", "repeat"),
                )
            self.assertEqual(sum(r.proposal.correct for r in arm_rows), 10)
        for i in study._batches(rows, 4):
            self.assertEqual(len(i), len({digest(checklist.source(rows[k])) for k in i}))

    def test_compare_wrong_refusals_and_missed_defects_on_the_same_source(self):
        rows = self.decisions()
        for i, row in enumerate(rows):
            p = row.proposal
            if p.family == "invoice" and p.condition == "computed" and p.correct:
                rows[i] = replace(row, verdict="reject")
            if p.family == "table" and p.condition == "both" and not p.correct:
                rows[i] = replace(row, verdict="accept")
            if p.family == "visits" and p.condition == "both" and p.correct:
                rows[i] = replace(row, verdict=None, status="malformed")
        data = checklist.report(rows)["models"][self.model.label]
        result = data["contrasts"]["computed_to_both"]
        self.assertEqual(result["fewer_rejections_of_correct_work"], 1)
        self.assertEqual(result["additional_defects_caught"], -1)
        self.assertEqual(result["changed_verdicts"]["correct_accept_to_missing"], 1)
        self.assertEqual((result["pairs_gained"], result["pairs_lost"]), (1, 2))
        self.assertEqual(data["arms"]["both"]["all"]["no_verdict_correct"], 1)
        self.assertEqual(result["rejection_test"]["workflows_better"], 1)

    def test_pause_resume_replay_and_provenance(self):
        run = lambda **kw: study.complete(self.plan, self.accept, grant.resolve, Mock(), **kw)
        self.assertEqual(run(limit=8, workers=4)["pending"], 92)
        self.assertEqual(self.accept.call_count, 8)
        with self.assertRaisesRegex(ValueError, "unsealed"):
            run(offline=True)
        data = run(workers=2)
        self.assertEqual(data["coverage"], {"finished": 100})
        self.assertEqual(run(offline=True), data)
        self.assertEqual(self.accept.call_count, 100)
        result = json.loads((self.root / "results.json").read_bytes())["models"][self.model.label]
        for group in result["arms"].values():
            self.assertEqual(group["all"]["pairs_verified"], 0)
            self.assertEqual(group["all"]["false_accept"], 10)
        with patch("iraa.grant.preflight") as ping, redirect_stdout(io.StringIO()):
            self.assertEqual(study.main([str(self.root), "--verify"]), 0)
            ping.assert_not_called()
        with self.assertRaisesRegex(ValueError, "existing export"):
            run()
        first = self.plan.path(0)
        first.write_text(first.read_text().replace('"output_tokens":1600', '"output_tokens":1'))
        with self.assertRaisesRegex(ValueError, "invalid review evidence"):
            run(offline=True)

    def test_never_repeat_a_failed_source_and_reconcile_only_attempts(self):
        with patch("iraa.grant._credential", return_value=b"test-only"), patch("iraa.grant._send") as send:
            budget = Budget(self.root.parent)
            budget.initialize()
            send.return_value = (400, b"")
            with self.assertRaises(ProviderError):
                study.complete(self.plan, grant.infer, grant.resolve, Mock())
            send.return_value = response()
            data = study.complete(self.plan, grant.infer, grant.resolve, Mock(), workers=2)
        self.assertEqual(send.call_count, 96)
        self.assertEqual(data["attempted"], 96)
        self.assertEqual(data["coverage"]["withheld"], 4)
        self.assertEqual(data["ungraded"], 5)
        rows = list(study.records(self.plan))
        known = [r for r in rows if r.status == "withheld"]
        self.assertTrue(all(checklist.source(r) == checklist.source(rows[0]) for r in known))
        diff = checklist.report(rows)["models"][self.model.label]["contrasts"]
        self.assertTrue(all(d == {"status": "incomplete"} for d in diff.values()))
        summary = collection.snapshot(self.root.parent, ["review"], [])["studies"]["counts"]
        self.assertEqual(summary["graded"], 95)
        audit = grant_audit.reconcile(budget, [self.root])
        self.assertEqual((audit["matched_calls"], audit["matched_without_usage"]), (95, 1))
        self.assertEqual(audit["no_output_without_hold"] + audit["holds_without_evidence"], 0)
        review_study._record(self.plan, known[0].index, self.accept)
        with self.assertRaisesRegex(ValueError, "submitted again"):
            list(study.records(self.plan))

    def test_wrong_plan_or_interrupted_review_stops_collection(self):
        self.plan.path(0).write_text("{")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            study.complete(self.plan, self.accept, grant.resolve, Mock())
        path = self.root / "checklist.json"
        data = json.loads(path.read_bytes())
        data["manifest"]["seeds"] = [1302]
        path.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "plan changed"):
            study.load(self.root)
        self.accept.assert_not_called()
