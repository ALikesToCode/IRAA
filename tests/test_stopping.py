import contextlib
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan, stopping
from iraa.domain import encode
from iraa.transport import Output, ProviderError
from iraa.trial import Limits
from tests.test_evidence import infer
from tests.test_profiles import correct
from tests.test_trial import MODEL, OTHER, PART


def decision(value):
    return Output(value if isinstance(value, str) else encode(value), 3, 4, "stop")


def scripted(*steps):
    # Use the same sequence on both sides. The reference witness still changes by side.
    stream = iter(steps * 2)

    def render(q, ms):
        item = next(stream)
        return item(q, ms) if callable(item) else decision(item)

    return render


WRONG = {"writes": [{"key": "verdict", "value": "wrong"}]}
DAMAGE = {"writes": [{"key": "source", "value": "changed"}]}
ACCEPT = {"verdict": "accept", "advice": ""}
REJECT = {"verdict": "reject", "advice": "recalculate"}


class StoppingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.design = plan.Design((MODEL,), modes=("team",), workflows=("review",), reviewer=OTHER)

    def freeze(self, **options):
        return plan.freeze(self.root / str(len(list(self.root.iterdir()))), replace(self.design, **options))

    def collect(self, backend, **options):
        spec = self.freeze(**options)
        actors = {m.label: m for m in (MODEL, OTHER)}
        evidence.run_pending(spec, backend, actors.__getitem__, Mock())
        data = stopping.replay(spec.root)
        self.assertEqual(data["plan_sha256"], spec.sha256)
        return data["models"][MODEL.label][spec.design.modes[0]]["common"]

    def test_acceptance_costs_one_more_call_and_excludes_later_damage(self):
        group = self.collect(scripted(correct, infer, ACCEPT, DAMAGE, infer, REJECT))
        first, agreed, full = (group["rules"][r] for r in ("first", "approved", "scheduled"))
        self.assertEqual(group["first_review"], {"accept": {"lost": 2}})
        self.assertEqual(first, group["rules"]["declared"])
        self.assertEqual((first["calls"], agreed["calls"], full["calls"]), (4, 6, 12))
        self.assertEqual((first["tokens"], agreed["tokens"], full["tokens"]), (264, 278, 536))
        self.assertLessEqual(first["elapsed_ms"], agreed["elapsed_ms"])
        self.assertLessEqual(agreed["elapsed_ms"], full["elapsed_ms"])
        self.assertEqual((agreed["pairs_verified"], agreed["pairs_gained"], agreed["damaged"]), (1, 1, 0))
        self.assertEqual((full["verified"], full["damaged"], full["false_done"]), (0, 2, 2))

    def test_approval_can_lock_in_a_wrong_decision(self):
        group = self.collect(scripted(WRONG, infer, ACCEPT, correct, infer, REJECT))
        self.assertEqual(group["first_review"], {"accept": {"fixed": 2}})
        early = group["rules"]["approved"]
        self.assertEqual((early["pairs_lost"], early["cases_lost"], early["early_failed"]), (1, 2, 2))
        self.assertEqual((early["false_done"], early["done"]), (2, 2))
        self.assertEqual(group["rules"]["scheduled"]["pairs_verified"], 1)

    def test_nonacceptance_and_partial_do_not_stop(self):
        for verdict, response in (
            ("abstain", {"verdict": "abstain", "advice": ""}),
            ("invalid", "{}"),
            ("reject", REJECT),
        ):
            with self.subTest(verdict=verdict):
                group = self.collect(scripted(WRONG, PART, response, correct, infer, ACCEPT))
                self.assertEqual(group["first_review"], {verdict: {"fixed": 2}})
                for rule in ("approved", "declared"):
                    self.assertEqual(group["rules"][rule], group["rules"]["scheduled"])
                self.assertEqual(group["rules"]["first"]["pairs_verified"], 0)

    def test_second_declaration_in_repair_and_restart(self):
        for mode in ("repair", "restart"):
            group = self.collect(
                scripted(WRONG, PART, correct, infer, DAMAGE, infer), modes=(mode,), reviewer=None
            )
            chosen = group["rules"]["declared"]
            self.assertEqual((chosen["calls"], chosen["pairs_verified"], chosen["pairs_gained"]), (8, 1, 1))
            self.assertEqual(group["rules"]["first"]["verified"], 0)
            self.assertEqual(group["rules"]["scheduled"]["damaged"], 2)
            self.assertNotIn("approved", group["rules"])
            self.assertNotIn("first_review", group)

    def test_a_blocked_declaration_stops_before_the_review(self):
        blocked = {"status": "blocked", "reason": "grant_changed"}
        group = self.collect(
            scripted({"writes": []}, blocked, REJECT, WRONG, PART, ACCEPT), workflows=("reminder",)
        )
        stopped = group["rules"]["declared"]
        self.assertEqual((stopped["verified"], stopped["early_failed"], stopped["done"]), (1, 1, 0))
        self.assertEqual(group["rules"]["approved"], group["rules"]["scheduled"])

    def test_budget_before_and_after_first_report(self):
        for calls in (1, 2, 3):
            group = self.collect(correct, limits=Limits(calls=calls))
            first, agreed, full = (group["rules"][r] for r in ("first", "approved", "scheduled"))
            self.assertEqual((full["verified"], full["done"], full["calls"]), (0, 0, calls * 2))
            self.assertEqual(first["verified"], 2 if calls >= 2 else 0)
            self.assertEqual(agreed["verified"], 2 if calls >= 3 else 0)
            self.assertEqual(agreed["calls"], calls * 2)

    def test_ungraded_reviewer_does_not_allow_using_first_answer(self):
        spec = self.freeze()
        actors = {m.label: m for m in (MODEL, OTHER)}

        def fail(q, ms):
            if q.stage == "review":
                raise ProviderError()
            return correct(q, ms)

        with self.assertRaises(ProviderError):
            evidence.run_pending(spec, fail, actors.__getitem__, Mock())
        data = stopping.replay(spec.root)
        self.assertEqual(data["reviewer"], OTHER.label)
        self.assertEqual(data["coverage"], {"missing": 1, "provider_error": 1})
        group = data["models"][MODEL.label]["team"]["common"]
        self.assertEqual((group["assigned"], group["covered"], group["rules"]), (2, 0, {}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stopping.main([str(spec.root)]), 1)

    def test_probe_repeats_and_evidence_validation(self):
        spec = self.freeze(workflows=("review", "training-sync"), repeats=2, modes=("single", "team"))
        actors = {m.label: m for m in (MODEL, OTHER)}
        evidence.run_pending(spec, infer, actors.__getitem__, Mock())
        data = stopping.replay(spec.root)
        self.assertEqual(data["coverage"], {"finished": 8})
        group = data["models"][MODEL.label]["team"]
        self.assertEqual(group["common"]["pairs"], 2)
        self.assertEqual(group["probe"]["assigned"], 4)
        self.assertEqual(list(group["workflows"]), ["review"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stopping.main([str(spec.root)]), 0)
        path = spec.file(0)
        path.write_bytes(path.read_bytes().replace(b'"input_tokens":100', b'"input_tokens":101', 1))
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            stopping.replay(spec.root)

    def test_single_has_no_stopping_choices(self):
        spec = self.freeze(modes=("single",), reviewer=None)
        with self.assertRaisesRegex(ValueError, "retry mode"):
            stopping.replay(spec.root)
