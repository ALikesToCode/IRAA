from __future__ import annotations

from dataclasses import replace
from itertools import product
from random import Random
from unittest import TestCase

from iraa.contingency import Job, Shift, evaluate, greedy, solve


def enumerate_shifts(shift: Shift):
    """Brute force every staffing choice and both full days on small fixtures."""
    table = {}
    for jobs in (shift.x, shift.y):
        full = shift.now + jobs
        outcomes = {}
        for staffing in product(*(row.allowed + "-" for row in full)):
            if any(
                j.parent and p != "-" and staffing[j.parent - 1] in (p, "-")
                for p, j in zip(staffing, full, strict=True)
            ):
                continue
            chosen = [(j, p) for j, p in zip(full, staffing, strict=True) if p != "-"]
            if any(
                sum(j.minutes for j, p in chosen if p == name) > n
                for name, n in zip(shift.people, shift.minutes, strict=True)
            ):
                continue
            split = len(shift.now)
            prefix = "".join(staffing[:split])
            outcomes.setdefault(prefix, []).append(
                (sum(j.points for j, _ in chosen), "".join(staffing[split:]))
            )
        for key, rows in outcomes.items():
            high = max(r[0] for r in rows)
            table.setdefault(key, []).append((high, [p for v, p in rows if v == high]))

    scores = {key: (min(x, y), x + y) for key, ((x, _), (y, _)) in table.items()}
    best = max(scores.values())
    winners = tuple(
        sorted(
            f"{key}/{first}/{last}"
            for key, ((_, a), (_, b)) in table.items()
            if scores[key] == best
            for first, last in product(a, b)
        )
    )
    foreknowledge = min(max(paths[i][0] for paths in table.values()) for i in (0, 1))
    return best, winners, scores, foreknowledge


class Contingency(TestCase):
    def setUp(self):
        self.shift = Shift((2, 2), (Job("AB", 2, 1, 0),), (Job("A", 2, 3, 0),), (Job("B", 2, 3, 0),))

    def test_perfect_information_is_unattainable_with_one_binding_opening(self):
        exact = solve(self.shift)
        self.assertEqual(exact.perfect_information, 4)
        self.assertEqual(exact.objective, (3, 6))
        self.assertEqual(exact.plans, ("-/A/B",))
        self.assertEqual(exact.by_start, {"-": (3, 6), "A": (1, 5), "B": (1, 5)})
        self.assertEqual(evaluate(self.shift, greedy(self.shift)).score, (1, 5))

    def test_independent_budgets_and_tied_solutions(self):
        j = Job("AB", 2, 3, 1)
        options = replace(self.shift, x=(j,), y=(j,))
        self.assertEqual(solve(options).plans, ("A/B/B", "B/A/A"))
        self.assertEqual(evaluate(options, "B/A/A").totals, (4, 4))
        self.assertEqual(evaluate(options, "-/A/-").errors, ("missing_parent",))
        self.assertEqual(evaluate(options, "A/A/B").errors, ("self_review", "overbooked"))
        self.assertEqual(evaluate(self.shift, "-/B/B").errors, ("unqualified",))
        self.assertIsNone(evaluate(options, "A/A/B").score)

    def test_worst_case_first_then_sum(self):
        j = self.shift.now[0]
        near = replace(self.shift, now=(j._replace(points=3),))
        self.assertEqual(solve(near).plans, ("A/-/B", "B/A/-"))
        self.assertEqual(solve(near).objective, (3, 9))
        heavy = replace(self.shift, x=(*self.shift.x, Job("A", 2, 100, 1)))
        self.assertEqual(evaluate(heavy, "B/-A/-").score, (1, 102))
        self.assertEqual(solve(heavy).plans, ("-/A-/B",))

    def test_input_and_format_boundaries(self):
        self.assertEqual(Shift.from_facts(self.shift.facts()), self.shift)
        for plan in ("", "A-B", "-/A/A/", "-/A/B ", "-/A/B\n", "A/b/B", "C/A/B", "A/A/AB"):
            self.assertEqual(evaluate(self.shift, plan).errors, ("format",))
        for row in (
            Job("AB", 1, 2, 1),
            Job("C", 1, 1, 0),
            Job("AA", 1, 1, 0),
            Job("B", 0, 2, 0),
            Job("A", 1, True, 0),
        ):
            with self.assertRaises(ValueError):
                replace(self.shift, now=(row,))
        for bad in ((), (-1, 2), (True, 2), (2, 3, 1, 4, 2)):
            with self.assertRaises(ValueError):
                replace(self.shift, minutes=bad)
        with self.assertRaises(ValueError):
            replace(self.shift, x=())

    def test_search_and_replay_match_independent_enumeration(self):
        rng = Random(7)
        for _ in range(120):

            def jobs(n, parents):
                return tuple(
                    Job(
                        rng.choice(["A", "AB", "BC", "C", "ABC"]),
                        rng.randint(1, 4),
                        rng.randint(1, 6),
                        rng.randint(0, parents),
                    )
                    for _ in range(n)
                )

            shift = Shift(tuple(rng.randint(1, 6) for _ in range(3)), jobs(3, 0), jobs(3, 3), jobs(2, 3))
            result = solve(shift)
            self.assertEqual(
                (result.objective, result.plans, result.by_start, result.perfect_information),
                enumerate_shifts(shift),
            )
            for plan in result.plans:
                self.assertEqual(evaluate(shift, plan).score, result.objective)
            self.assertEqual(evaluate(shift, greedy(shift)).errors, ())
