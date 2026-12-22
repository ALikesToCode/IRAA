from __future__ import annotations

import json
import unittest
from itertools import batched, product

from iraa.release_cases import CHANGES, EXTRA_REVIEWS, cases, contrast
from iraa.release_desk import Check, Desk, Job, Schedule, Seat, correction, diagnose, greedy, solve


def exhaustive(facts: dict) -> dict[str, str]:
    # Enumerate products from the three public tables. Do not use the solver's eligibility or debit.
    gates, choices = [], []
    for i, (head, writer, prior, frozen, taken, skill, _, _) in enumerate(facts["jobs"], 1):
        checks = sorted((n, s) for row, h, n, s in facts["checks"] if (row, h) == (i, head))
        available = [
            name for name, skills, _ in facts["seats"] if name not in (writer, prior) and skill in skills
        ]
        ready = bool(checks and checks[-1][1] == "pass")
        gate = next(
            letter
            for letter, condition in zip(
                "FCPIY", (frozen, taken, not ready, not available, True), strict=True
            )
            if condition
        )
        gates.append(gate)
        choices.append([*available, "-"] if gate == "Y" else ["-"])
    best, winner = None, {}
    for plan in product(*choices):
        free = {s: m for s, _, m in facts["seats"]}
        points = 0
        for name, job in zip(plan, facts["jobs"], strict=True):
            if name != "-":
                free[name] -= job[6]
                points += job[7]
        if min(free.values()) < 0:
            continue
        rank = (points, -plan.count("-"), tuple("-DCBA".index(s) for s in plan))
        if best is None or rank > best:
            best = rank
            winner = {
                "audit": "".join(gates),
                "plan": "".join(plan),
                "points": str(points),
                "balances": ",".join(str(free[k]) for k in "ABCD"),
            }
    return winner


class ReleaseDeskTests(unittest.TestCase):
    def test_public_tables_match_full_search_and_change_one_cell(self):
        for seed in (0, 173, 9311):
            for kind in CHANGES + EXTRA_REVIEWS:
                with self.subTest(seed=seed, kind=kind):
                    (a, left), (b, right) = contrast(seed, kind)
                    self.assertEqual(left.fields(), exhaustive(a.facts()))
                    self.assertEqual(right.fields(), exhaustive(b.facts()))
                    changed = [
                        (key, index)
                        for key, rows in a.facts().items()
                        for row_a, row_b in zip(rows, b.facts()[key], strict=True)
                        for index, (x, y) in enumerate(zip(row_a, row_b, strict=True))
                        if x != y
                    ]
                    self.assertEqual(
                        changed,
                        [
                            {
                                "receipt": ("checks", 3),
                                "claim": ("jobs", 4),
                                "author": ("jobs", 1),
                                "previous": ("jobs", 2),
                                "capacity": ("seats", 2),
                                "value": ("jobs", 7),
                                "total": ("jobs", 7),
                                "time": ("seats", 2),
                            }[kind]
                        ],
                    )
                    self.assertEqual(left.plan == right.plan, kind in EXTRA_REVIEWS)
                    for by_value in (False, True):
                        candidate = greedy(a, value_first=by_value)
                        self.assertTrue(diagnose(a, candidate.fields(), left)["legal"])
                        self.assertLess(candidate.points, left.points)

    def test_precedence_current_head_and_full_receipt_history(self):
        default = Job(7, "W", "-", 0, 0, "L", 3, 7)
        jobs = (
            default._replace(frozen=1, claimed=1),
            default._replace(claimed=1),
            default,
            default,
            default._replace(author="A", previous="B"),
            default,
        )
        seats = (Seat("A", "L", 1), Seat("B", "LX", 2), Seat("C", "D", 4), Seat("D", "D", 4))
        checks = (
            Check(3, 6, 5, "pass"),
            Check(4, 7, 4, "queued"),
            Check(4, 7, 3, "pass"),
            Check(4, 6, 9, "pass"),
            Check(5, 7, 1, "pass"),
            Check(6, 7, 8, "pass"),
        )
        desk = Desk(jobs, checks, seats)
        self.assertEqual(solve(desk), Schedule("FCPPIY", "------", 0, (1, 2, 4, 4)))
        bad = diagnose(desk, {"plan": "ABCDBA", "balances": "-5,-4,1,1", "points": "42"}, solve(desk))
        self.assertTrue(bad["points_consistent"] and bad["balances_consistent"])
        self.assertFalse(bad["legal"])
        self.assertIsNone(bad["points_missed"])
        self.assertEqual(
            {r for e in bad["errors"] for r in e["reasons"]},
            {"capacity", "frozen", "claimed", "no_current_pass", "wrong_skill", "previous_reviewer"},
        )
        self.assertIn("self_review", diagnose(desk, {"plan": "----A-"}, solve(desk))["errors"][0]["reasons"])

    def test_seat_ids_bind_debits_and_balances_even_in_a_different_order(self):
        seats = (Seat("B", "X", 5), Seat("A", "X", 2), Seat("C", "D", 4), Seat("D", "D", 4))
        jobs = (Job(10, "W", "-", 0, 0, "X", 3, 10),)
        checks = (Check(1, 10, 1, "pass"),)
        desk = Desk(jobs, checks, seats)
        self.assertEqual(solve(desk), Schedule("Y", "B", 10, (2, 2, 4, 4)))
        self.assertEqual(
            diagnose(desk, {"plan": "A"}, solve(desk))["errors"], [{"row": 1, "reasons": ["capacity"]}]
        )
        for invalid in (seats[:-1], seats + seats[:1], seats[:-1] + seats[:1]):
            with self.assertRaisesRegex(ValueError, "one seat each"):
                Desk(jobs, checks, invalid)

    def test_break_ties_by_count_then_seat_then_earlier_row(self):
        seats = (Seat("A", "X", 2), Seat("B", "X", 1), Seat("C", "D", 4), Seat("D", "D", 9))
        job = Job(8, "W", "-", 0, 0, "X", 1, 2)
        desk = Desk(
            (job._replace(cost=2, value=4), job, job, job, job),
            tuple(Check(i, 8, 1, "pass") for i in range(1, 6)),
            seats,
        )
        best = solve(desk)
        self.assertEqual(best, Schedule("YYYYY", "-AAB-", 6, (0, 0, 4, 9)))
        wrong_count = diagnose(desk, {"plan": "AB---"}, best)
        self.assertTrue(wrong_count["top_value"])
        self.assertFalse(wrong_count["top_count"])
        other = diagnose(desk, {"plan": "-ABA-"}, best)
        self.assertTrue(other["top_count"])
        self.assertFalse(other["plan_correct"])
        self.assertFalse(diagnose(desk, {"plan": " AAB-"}, best)["plan_valid"])

    def test_review_demands_a_specific_first_correction(self):
        roles = cases(9311, "reviewer")
        corrections = []
        for a, b in batched(roles, 2):
            self.assertEqual(a.facts["proposal"], b.facts["proposal"])
            events = [c.alternatives[0][0].value for c in (a, b)]
            self.assertEqual(events.count("approve"), 1)
            corrections.extend(e.partition(":")[0] for e in events if e != "approve")
        self.assertEqual(
            corrections, ["audit", "audit", "plan", "plan", "plan", "plan", "points", "balances"]
        )
        expected = Schedule("PYY", "-BA", 7, (1, 2, 3, 4))
        proposal = {"audit": "YYI", "plan": "A--", "points": "8", "balances": "2,0,0,1"}
        self.assertEqual(correction(proposal, expected), "audit:1:P")
        self.assertEqual(correction(proposal | {"audit": "PYY"}, expected), "plan:1:-")

    def test_invalid_seed_or_role(self):
        for seed in json.loads('[1.0,true,"8"]'):
            with self.assertRaises(ValueError):
                cases(seed, "worker")
        with self.assertRaises(ValueError):
            cases(9, "planner")
        with self.assertRaises(ValueError):
            contrast(9, "unknown")
