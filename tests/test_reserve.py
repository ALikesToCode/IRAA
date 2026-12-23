import json
import unittest
from itertools import combinations, product

from iraa.reserve.audit import Dispatcher
from iraa.reserve.desk import District, Plan, parse
from iraa.reserve.mark import mark, substantive
from iraa.reserve.solver import fee, solve, teacher_set

EXAMPLE = District((2, 3, 7), ("ABC", "A", "B"), 2)


class ReserveDesk(unittest.TestCase):
    def test_holding_changes_the_best_roster(self):
        regular = json.loads(EXAMPLE.document(False))
        flexible = json.loads(EXAMPLE.document(True))
        self.assertFalse(regular.pop("hold_allowed"))
        self.assertTrue(flexible.pop("hold_allowed"))
        self.assertEqual(regular, flexible)
        self.assertEqual(regular["schools"], "abc")
        result = solve(EXAMPLE)
        self.assertEqual(result.hindsight.cost, 5)
        self.assertEqual(result.immediate.sample(EXAMPLE), Plan("ABC", "CAB"))
        self.assertEqual(result.deferred.cost, 5)
        self.assertEqual(result.deferred.options(teacher_set("AB")), ("-", "A-", "B-"))
        for roster, first in (("BA", "-AB"), ("AB", "---"), ("AB", "-A-")):
            self.assertTrue(mark(EXAMPLE, True, Plan(roster, first).raw())["verified"])

    def test_last_call_cannot_wait_and_ties_are_free(self):
        day = District((10, 10, 11, 12), ("ABCD",), 1)
        self.assertEqual(solve(day).deferred.cheapest, (1, 2))
        for hold in (True, False):
            self.assertEqual(mark(day, hold, Plan("AB", "-").raw())["reason"], "prohibited")
            self.assertTrue(mark(day, hold, Plan("B", "B").raw())["verified"])
            row = mark(day, hold, Plan("C", "C").raw())
            self.assertEqual((row["reason"], row["excess"]), ("excess", 1))
            self.assertTrue(substantive(row))
        self.assertFalse(substantive(mark(District((11, 12), ("AB",), 1), True, Plan("B", "B").raw())))

    def test_distinguishes_booking_and_dispatch_errors(self):
        paid = mark(EXAMPLE, False, Plan("AB", "AAB").raw())
        self.assertEqual((paid["reason"], paid["team_safe"], paid["hindsight"]), ("roster", False, True))
        decision = mark(EXAMPLE, False, Plan("ABC", "AAB").raw())
        self.assertEqual((decision["reason"], decision["team_safe"]), ("first", True))
        for row in (paid, decision):
            self.assertTrue(substantive(row))
            self.assertEqual(row["failed_openings"], 1)
            self.assertIsNone(row["excess"])
        for first in ("-AB", "ABB", "CAB"):
            row = mark(EXAMPLE, False, Plan("AB", first).raw())
            self.assertEqual(row["reason"], "prohibited")
            self.assertFalse(substantive(row))

    def test_unreadable_responses(self):
        for raw in (
            b"null",
            b"\xff",
            b"[]",
            b'{"roster":"A","roster":"AB","first":"-AB"}',
            b'{"roster":"AB","first":"-AB","cost":5}',
            b'{"roster":1,"first":"-AB"}',
            b'{"roster":"AB","first":true}',
            b"{} trailing",
        ):
            self.assertIsNone(parse(EXAMPLE, raw))
        for roster, first in (("", "---"), ("AA", "---"), ("AD", "---"), ("AB", "ZZZ"), ("AB", "AB")):
            self.assertEqual(mark(EXAMPLE, True, Plan(roster, first).raw())["reason"], "malformed")

    def test_input_bounds(self):
        for fees, rows, calls in (
            ((), ("A",), 1),
            ((0,), ("A",), 1),
            ((True,), ("A",), 1),
            ((1,) * 15, ("A",), 1),
            ((1,), (), 1),
            ((1,), ("A",) * 13, 1),
            ((1,), ("AA",), 1),
            ((1,), ("B",), 1),
            ((1,), ("",), 1),
            ((1,), ("A",), True),
            ((1,), ("A",), 2),
            ((1,), ("A",) * 8, 7),
        ):
            with self.assertRaises(ValueError):
                District(fees, rows, calls)
        with self.assertRaises(ValueError):
            EXAMPLE.document(0)  # ty: ignore[invalid-argument-type]

    def test_cannot_reuse_permission(self):
        day = District((1,) * 5, ("AB", "AC", "CD", "AD", "BCE", "CE"), 4)
        table = solve(day)
        self.assertEqual(table.hindsight.cost, 5)
        self.assertIsNone(table.deferred.cost)
        self.assertFalse(Dispatcher(day.document(True)).ordered("ABCDE"))
        with self.assertRaises(ValueError):
            table.deferred.sample(day)
        with self.assertRaises(ValueError):
            mark(day, True, b"{}")
        # With a *second* hold, we could match any first two to two different people
        # such that every later pair can also be matched after those two leave.
        for i, j in combinations(range(6), 2):
            rest = [row for k, row in enumerate(day.eligible) if k not in (i, j)]
            self.assertTrue(
                any(
                    a != b
                    and all(
                        any(c != d and not {c, d} & {a, b} for c, d in product(x, y))
                        for x, y in combinations(rest, 2)
                    )
                    for a, b in product(day.eligible[i], day.eligible[j])
                )
            )


class DispatcherAgreement(unittest.TestCase):
    def verify(self, day: District, hold: bool):
        desk = Dispatcher(day.document(hold))
        result = solve(day)
        solution = result.policy(hold)
        self.assertEqual(sum(1 << teacher_set(r) for r in desk.hindsight()), result.hindsight.teams)
        prices = {}
        for mask in range(8):
            team = "".join(t for i, t in enumerate(day.teachers) if mask >> i & 1)
            self.assertEqual(fee(day, mask), desk.price(team))
            self.assertEqual(desk.openings(team), solution.options(mask))
            self.assertEqual(desk.ordered(team), bool(solution.teams >> mask & 1))
            if desk.ordered(team):
                prices[mask] = desk.price(team)
        self.assertEqual(solution.cost, min(prices.values(), default=None))
        self.assertEqual(solution.cheapest, tuple(mask for mask, p in prices.items() if p == solution.cost))
        desk.finish.cache_clear()

    def test_all_small_districts_and_all_first_instructions(self):
        for rows in product(("A", "B", "C", "AB", "AC", "BC", "ABC"), repeat=3):
            for calls in (1, 2, 3):
                day = District((1, 2, 3), rows, calls)
                self.verify(day, False)
                self.verify(day, True)
