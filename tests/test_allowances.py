import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan
from iraa.cli import dispatch, parser
from iraa.transport import Output
from iraa.trial import Limits
from tests.test_evidence import infer
from tests.test_profiles import correct
from tests.test_trial import MODEL, OTHER


def truncated(q, ms):
    if q.stage == "write":
        return Output("{", 4, 1024, "length")
    return infer(q, ms)


class AllowanceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = plan.Design((MODEL,), ("single",), workflows=("review", "training-sync"))
        self.more = replace(self.base, limits=Limits(generated=8192, per_call=4096))

    def make(self, name, design, backend=None):
        study = plan.freeze(self.root / name, design)
        if backend:
            evidence.run_pending(study, backend, lambda _: design.workers[0], Mock())
        return str(study.root)

    def compare(self, *studies):
        return dispatch(parser().parse_args(["compare-limits", *studies]))

    def test_first_baseline_and_replicates_are_preserved(self):
        def review(q, ms):
            if q.stage == "write" and "base" in q.context["facts"]:
                return correct(q, ms)
            return infer(q, ms)

        base = replace(self.base, repeats=2)
        before = self.make("base", base, truncated)
        repeat = self.make("repeat", base, review)
        after = self.make("more", replace(self.more, repeats=2), review)
        result = self.compare(after, before, repeat)
        row = result["models"][MODEL.label]
        self.assertEqual(row["baseline"]["planned"], 4)
        self.assertEqual(row["baseline"]["usage"]["length_stops"], 4)
        self.assertEqual(row["expanded"]["verified"], 4)
        self.assertEqual(row["changes"]["cases_gained"], 4)
        self.assertEqual(row["changes"]["pairs_gained"], 2)
        self.assertEqual(row["changes"]["gained_from_truncated"], 4)
        self.assertEqual(row["changes"]["pairs_lost"], 0)
        self.assertEqual(result["baseline_repeats"][0]["verification_changed"], 4)

    def test_incomplete_setting_does_not_earn_a_comparison(self):
        before = self.make("base", self.base, infer)
        after = self.make("more", self.more)
        row = self.compare(after, before)["models"][MODEL.label]
        self.assertEqual(row["expanded"]["covered"], 0)
        self.assertIsNone(row["changes"])

    def test_match_before_comparing_and_count_losses(self):
        before = self.make("base", replace(self.base, workflows=("review",)), correct)
        more = replace(self.more, workflows=("review",))
        after = self.make("more", more, infer)
        row = self.compare(after, before)["models"][MODEL.label]
        self.assertEqual(row["changes"]["cases_lost"], 2)
        self.assertEqual(row["changes"]["pairs_lost"], 1)
        for i, design in enumerate(
            (
                replace(more, seeds=(42,)),
                replace(more, repeats=2),
                replace(more, workers=(OTHER,)),
                replace(more, workers=(replace(MODEL, sha256="e" * 64),)),
                replace(more, limits=replace(more.limits, elapsed_ms=200000)),
                replace(more, limits=replace(more.limits, calls=4)),
                replace(more, limits=self.base.limits),
            )
        ):
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.compare(self.make(str(i), design), before)
