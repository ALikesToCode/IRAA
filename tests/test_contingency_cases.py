from __future__ import annotations

from itertools import batched, product
from unittest import TestCase
from unittest.mock import patch

from iraa.contingency import Shift, evaluate, greedy
from iraa.contingency_audit import audit, independent
from iraa.contingency_cases import CHANGES, LEVELS, ROLES, cases, contrast
from iraa.controls import check
from tests.test_contingency import enumerate_shifts


def differences(first, second):
    if isinstance(first, tuple):
        return sum(differences(a, b) for a, b in zip(first, second, strict=True))
    return int(first != second)


class PairedShifts(TestCase):
    def test_independent_solution_for_every_size(self):
        report = audit(9721)
        self.assertEqual(len(report), 6)
        for name, row in report.items():
            self.assertEqual(row["shifts"], 8)
            self.assertGreaterEqual(row["cost_of_commitment"], 4)
            bounds = LEVELS[name.split("-")[1]].starts
            for key in ("min_starts", "max_starts"):
                self.assertIn(row[key], bounds)
        for role in ROLES:
            for kind in CHANGES:
                for p in contrast(9721, "small", kind, role)[:2]:
                    result = independent(p.day)
                    self.assertEqual(
                        (result.objective, result.plans, result.by_start, result.perfect_information),
                        enumerate_shifts(p.day),
                    )

    def test_one_fact_and_both_afternoons_are_already_optimal(self):
        for role, level in product(ROLES, LEVELS):
            sample = cases(9721, level, role)
            controls = check(sample)
            self.assertEqual(controls["passes"]["reference"], 8)
            self.assertFalse(any(n for k, n in controls["passes"].items() if k != "reference"))
            for change, (first, second) in zip(CHANGES, batched(sample, 2), strict=True):
                good, bad, proposal = contrast(9721, level, change, role)
                self.assertEqual(first.request, second.request)
                self.assertEqual(first.fields, second.fields)
                self.assertEqual(
                    sum(
                        differences(a, b)
                        for a, b in zip(first.facts.values(), second.facts.values(), strict=True)
                    ),
                    1,
                )
                self.assertFalse(good.best.starts & bad.best.starts)
                self.assertIn(proposal, good.best.plans)
                start = proposal.split("/")[0]
                self.assertEqual(evaluate(bad.day, proposal).score, bad.best.by_start[start])
                self.assertLess(bad.best.by_start[start], bad.best.objective)
                self.assertFalse(all(greedy(p.day) in p.best.plans for p in (good, bad)))
                self.assertEqual(Shift.from_facts(first.facts), good.day)
                self.assertEqual(Shift.from_facts(second.facts), bad.day)
                for case, p in ((first, good), (second, bad)):
                    expected = {"approve"} if role == "reviewer" and case.variant == 0 else set(p.best.plans)
                    self.assertEqual({writes[0].value for writes in case.alternatives}, expected)
                    self.assertEqual(case.facts.get("proposal"), proposal if role == "reviewer" else None)

    def test_design_guards_and_independent_check(self):
        for bad in (
            (True, "small", "value", "worker"),
            (7, "extra", "capacity", "worker"),
            (7, "large", "unrelated", "reviewer"),
            (7, "small", "value", "guest"),
        ):
            with self.assertRaises(ValueError):
                contrast(*bad)
        with (
            patch("iraa.contingency_audit.independent", return_value=None),
            self.assertRaisesRegex(ValueError, "solver"),
        ):
            audit(9721)
