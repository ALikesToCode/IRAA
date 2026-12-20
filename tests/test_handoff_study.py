import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import collection, grant, grant_audit, handoff_study, review_study
from iraa.dockets import locate, samples, study
from iraa.domain import digest, encode
from iraa.grant_budget import Budget
from iraa.review_handoff import _select
from iraa.transport import Output, ProviderError
from tests.test_dockets import ACTOR, solve
from tests.test_trial import ACCEPT


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = study.freeze(self.root / "journal", (ACTOR,), (1123,), 12, ("review",))
        self.folder = self.root / "handoff"
        self.judge = Mock(return_value=Output(encode(ACCEPT), 200, 1500, "stop"))

    def prepare(self, infer=solve):
        study.complete(self.source, infer, grant.resolve, Mock())
        return handoff_study.freeze(self.folder, "journal", ACTOR)

    def results(self):
        return json.loads((self.folder / "results.json").read_bytes())

    def test_signed_row_only_and_no_grade_or_worker_in_prompt(self):
        spec = self.prepare()
        self.assertEqual((spec.size, len(spec.jobs)), (8, 6))
        self.assertEqual(len(set(spec.groups)), 2)
        payloads = set()
        for job in spec.jobs:
            self.assertIsNotNone(job.decisions)
            full, selected = (spec.items[i] for i in job.decisions or ())
            a, b = (p.request(ACTOR) for p in (full, selected))
            self.assertEqual(a.token_limit, 4096)
            self.assertEqual(
                a.context.keys(),
                {
                    "fields",
                    "request",
                    "facts",
                    "initial",
                    "current",
                    "receipts",
                    "feedback",
                    "block_reasons",
                    "worker_report",
                    "protocol_errors",
                },
            )
            self.assertEqual({**a.context, "facts": b.context["facts"]}, b.context)
            self.assertEqual(len(a.context["facts"]["journal"]), 12)
            self.assertEqual(len(b.context["facts"]["journal"]), 1)
            self.assertEqual(locate(a.context["facts"]), locate(b.context["facts"]))
            payloads.update(digest(grant.payload(q)) for q in (a, b))
        self.assertEqual(len(payloads), 8)
        for case in samples("review", 1123, 12):
            selected = _select(case)
            sibling = samples("review", 1123, 12)[case.variant]
            self.assertEqual(selected.facts, sibling.facts)

    def test_local_reader_only_sees_identical_selected_proposals(self):
        hosted = self.prepare()
        reviewer = replace(ACTOR, name="local:1", backend="ollama/test")
        folder = self.root / "second-reader"
        plan = handoff_study.freeze(folder, "journal", ACTOR, local=reviewer)
        self.assertEqual((plan.size, len(plan.jobs)), (2, 6))
        self.assertEqual(plan.items, tuple(p for p in hosted.items if p.condition == "selected"))
        for job, original in zip(plan.jobs, hosted.jobs, strict=True):
            assert job.decisions and original.decisions
            self.assertEqual(len(job.decisions), 1)
            self.assertEqual(replace(job, decisions=original.decisions), original)
            self.assertEqual(plan.items[job.decisions[0]], hosted.items[original.decisions[1]])
        with self.assertRaisesRegex(ValueError, "expected a local reviewer"):
            handoff_study.freeze(self.root / "bad", "journal", ACTOR, local=ACTOR)
        with self.assertRaisesRegex(ValueError, "reviewer changed"):
            handoff_study.complete(plan, self.judge, lambda _: ACTOR, Mock())
        self.judge.assert_not_called()
        with (
            patch("iraa.grant.preflight", side_effect=AssertionError),
            patch("iraa.grant.infer", side_effect=AssertionError),
            patch("iraa.ollama.resolve", return_value=reviewer) as lookup,
            patch("iraa.ollama.infer", self.judge),
            patch("sys.stdout"),
            patch("sys.stderr"),
        ):
            for flags in ([str(folder), "--resume", "--grant"], [str(hosted.root), "--resume"]):
                with self.assertRaises(SystemExit):
                    handoff_study.main(flags)
            self.assertEqual(handoff_study.main([str(folder), "--resume"]), 0)
            self.assertEqual(handoff_study.main([str(folder), "--verify"]), 0)
            lookup.assert_called_once_with(reviewer.label)
        self.assertEqual(self.judge.call_count, 2)
        data = json.loads((folder / "results.json").read_bytes())
        self.assertEqual(list(data["presentations"]), ["selected"])
        self.assertEqual(data["presentations"]["selected"]["jobs"], {"accept_correct": 6})
        self.assertIsNone(data["contrast"])
        self.assertEqual(collection.snapshot(self.root, [folder.name], [])["studies"]["counts"]["planned"], 2)

    def test_pause_then_finish_and_verify_distinct_requests(self):
        spec = self.prepare()
        partial = handoff_study.complete(spec, self.judge, grant.resolve, Mock(), limit=3)
        self.assertEqual(partial["remaining"], 5)
        first = spec.path(0).read_bytes()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            handoff_study.complete(spec, Mock(), Mock(), Mock(), offline=True)
        receipt = handoff_study.complete(spec, self.judge, grant.resolve, Mock())
        self.assertEqual((receipt["attempted"], self.judge.call_count), (8, 8))
        self.assertEqual(first, spec.path(0).read_bytes())
        data = self.results()
        for key, n in (("full", 6), ("selected", 2)):
            arm = data["presentations"][key]
            self.assertEqual(arm["attempted"], n)
            self.assertEqual(arm["output_tokens"], n * 1500)
            self.assertEqual(arm["jobs"]["accept_correct"], 6)
        self.assertIsNone(data["contrast"]["sign_p"])
        with patch("iraa.grant.infer", side_effect=AssertionError):
            snapshot = collection.snapshot(self.root, ["journal", "handoff"], [])
        self.assertEqual(snapshot["studies"]["counts"]["planned"], 20)
        with (self.folder / "results.json").open("a") as out:
            out.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            handoff_study.complete(spec, Mock(), Mock(), Mock(), offline=True)

    def test_real_errors_trigger_asymmetric_controls_and_one_vote_per_workflow(self):
        def wrong(req, deadline):
            if req.stage == "write":
                return Output(encode({"writes": []}), 12, 6, "stop")
            return solve(req, deadline)

        def review(req, deadline):
            verdict = "reject" if len(req.context["facts"]["journal"]) == 1 else "accept"
            return Output(encode({"verdict": verdict, "advice": "Check the change."}), 20, 25, "stop")

        spec = self.prepare(wrong)
        handoff_study.complete(spec, review, grant.resolve, Mock())
        report = self.results()
        self.assertEqual(report["submitted_wrong"], 6)
        self.assertEqual(report["contrast"]["avoided_by_workflow"], {"review": 6})
        self.assertEqual(report["contrast"]["sign_p"], 1.0)
        self.assertEqual(len(report["contrast"]["accepted_errors"]["full"]), 6)
        self.assertEqual(report["presentations"]["selected"]["jobs"], {"reject_wrong": 6})

    def test_missing_worker_and_review_budget_exhaustion_are_distinct(self):
        index = next(i for i, t in enumerate(self.source.design.schedule()) if "~late" in t.case.workflow)
        if index:
            study.complete(self.source, solve, grant.resolve, Mock(), limit=index)
        with self.assertRaises(ProviderError):
            study.complete(self.source, Mock(side_effect=ProviderError("down")), grant.resolve, Mock())
        spec = self.prepare()
        over = replace(self.judge.return_value, output_tokens=4097)
        handoff_study.complete(spec, Mock(return_value=over), grant.resolve, Mock())
        data = self.results()
        self.assertEqual(data["worker_ungraded"], 1)
        self.assertEqual(data["worker_holds"], 1)
        self.assertEqual(data["coverage"], {"budget": spec.size})
        self.assertIsNone(data["contrast"])
        for arm in data["presentations"].values():
            self.assertEqual(arm["jobs"], {"no_verdict_correct": 5})

    def test_partial_unnamed_and_missing_reports_do_not_earn_review_credit(self):
        reports = iter(
            [{"status": "partial", "reason": "none"}, {"status": "blocked", "reason": "none"}, {}] * 4
        )

        def partial(req, deadline):
            if req.stage == "report":
                return Output(encode(next(reports)), 10, 12, "stop")
            return solve(req, deadline)

        spec = self.prepare(partial)
        self.assertEqual(spec.size, 0)
        handoff_study.complete(spec, self.judge, grant.resolve, Mock())
        self.judge.assert_not_called()
        self.assertEqual(self.results()["worker_holds"], 6)

    def test_failed_proposal_is_held_and_never_inferred_twice(self):
        spec = self.prepare()
        with self.assertRaises(ProviderError):
            handoff_study.complete(
                spec, Mock(side_effect=ProviderError("unavailable")), grant.resolve, Mock()
            )
        receipt = handoff_study.complete(spec, self.judge, grant.resolve, Mock())
        self.assertEqual(receipt["coverage"], {"finished": 4, "provider_error": 1, "withheld": 3})
        self.assertEqual(self.judge.call_count, 4)
        self.assertIsNone(self.results()["contrast"])
        i = next(i for i, k in enumerate(spec.groups) if i and k == spec.groups[0])
        review_study._record(spec, i, self.judge)
        with self.assertRaisesRegex(ValueError, "reconsidered"):
            list(handoff_study.records(spec))

    def test_source_changes_and_path_escape_rejected(self):
        with self.assertRaisesRegex(ValueError, "journal folder"):
            handoff_study.freeze(self.folder, "../journal", ACTOR)
        self.prepare()
        with (self.source.root / "results.json").open("a") as out:
            out.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            handoff_study.load(self.folder)

    def test_reconciliation_only_charges_distinct_calls(self):
        ledger = Budget(self.root)
        ledger.initialize()

        def infer(req, deadline):
            out = self.judge(req, deadline) if req.stage == "review" else solve(req, deadline)
            ticket = ledger.reserve(req.signature, req.actor.effort)
            ledger.settle(
                ticket,
                {
                    "input_tokens": out.input_tokens,
                    "output_tokens": out.output_tokens,
                    "total_tokens": out.input_tokens + out.output_tokens,
                },
                req.token_limit,
            )
            return out

        spec = self.prepare(infer)
        handoff_study.complete(spec, infer, grant.resolve, Mock())
        audit = grant_audit.reconcile(ledger, [self.source.root, self.folder])
        self.assertTrue(audit["balanced"])
        self.assertEqual(audit["matched_calls"], 24 + 8)
