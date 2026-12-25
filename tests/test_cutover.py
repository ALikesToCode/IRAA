"""Exercise every decision, including an order that reaches the goal through a closure."""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from iraa.cutover.crosscheck import aligned, read_rows, rebuild, verify_order
from iraa.cutover.design import Pair, draw, separated
from iraa.cutover.development import beam
from iraa.cutover.sheet import DESKS, GOAL, ROWS, TARGET, Duty, Sheet
from iraa.cutover.solve import allowed, distances, near, solve
from iraa.cutover.study import design, verify
from iraa.cutover.trial import Outcome, brief, evaluate, parse


class CutoverTests(unittest.TestCase):
    pair: Pair
    sheet: Sheet
    shortest: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.pair = draw(5)
        cls.sheet = cls.pair.before
        cls.shortest = solve(cls.sheet).shortest()

    def test_contract(self):
        self.assertEqual(parse("Move a Bc\tA\nA note"), "ABCA")
        self.assertEqual(parse("MOVE REVIEW"), "REVIEW")
        for bad in ("", "MOVE Z", "MOVE A\nmove B", "MOVE", "MOVE C.", "MOVE ĸ", "MOVE B2", "A MOVE B"):
            self.assertEqual(evaluate(self.sheet, bad), Outcome("invalid"))
        self.assertEqual(evaluate(self.sheet, "MOVE REVIEW"), Outcome("review"))
        self.assertLess(len(brief(self.sheet).encode()), 4000)

    def test_rows_and_display(self):
        self.assertFalse(Duty(1, 2).valid())
        self.assertFalse(Duty(3, 5).valid())
        self.assertTrue(Duty(3, 4).valid())
        with self.assertRaises(ValueError):
            Sheet((self.sheet.duties[0],) * ROWS)
        for text in (
            brief(self.sheet).replace("02  |", "03  |"),
            brief(self.sheet).replace("01  |", "01  | #"),
        ):
            with self.assertRaises(ValueError):
                read_rows(text)

    def test_one_service_change_and_no_shared_route(self):
        before, after = self.pair.before, self.pair.after
        diff = [(a, b) for a, b in zip(before.duties, after.duties, strict=True) if a != b]
        self.assertEqual(len(diff), 1)
        a, b = diff[0]
        self.assertEqual(a.old ^ b.old, a.new ^ b.new)
        self.assertEqual((a.old ^ b.old).bit_count(), 1)
        self.assertTrue(separated(solve(before), solve(after)))
        self.assertFalse(separated(solve(before), solve(before)))
        self.assertGreater(distances(allowed(before) & allowed(after), 0).get(GOAL, 24), 23)
        self.assertEqual(self.pair, draw(5))

    def test_rollback_is_required(self):
        for sheet in (self.sheet, self.pair.after):
            routes = solve(sheet)
            self.assertIn(routes.start[GOAL], (21, 23))
            self.assertGreaterEqual(len(routes.start), 100)
            self.assertGreater(distances(allowed(sheet), 0, no_rollback=True).get(GOAL, 24), 23)
            self.assertTrue(any(routes.shortest().count(c) >= 3 for c in TARGET))
            self.assertEqual(evaluate(sheet, "MOVE " + routes.shortest()).decision, "pass")

    def test_one_lost_letter_does_not_imply_a_substantial_error(self):
        route = self.shortest
        for x in (route[1:], route[:-1], route[:2] + route[4:], route[:-1] + route[0], route + route[-1] * 2):
            result = evaluate(self.sheet, "MOVE " + x)
            self.assertTrue(result.within_two_edits)
            self.assertFalse(result.material)
        self.assertEqual(evaluate(self.sheet, "MOVE " + route[:-1]).decision, "unfinished")
        self.assertEqual(len(route), 21)
        self.assertEqual(evaluate(self.sheet, "MOVE " + route + route[-1] * 2).decision, "pass")
        over = evaluate(self.sheet, "MOVE " + route + route[-1] * 4)
        self.assertEqual(over, Outcome("over", 25, 0, 0, 0, 2, True, False))
        self.assertTrue(evaluate(self.sheet, "MOVE " + route + route[-1] * 6).material)

    def test_real_disruption_and_threshold_are_separate(self):
        lost = evaluate(self.sheet, "MOVE " + TARGET)
        self.assertEqual(lost.wrong_desks, 0)
        self.assertEqual(lost.decision, "gap")
        self.assertTrue(lost.material)
        copy = evaluate(self.pair.after, "MOVE " + self.shortest)
        self.assertEqual(copy.closed_services, 1)
        self.assertFalse(copy.within_two_edits)
        self.assertFalse(copy.material)
        verify_order(self.pair.after, self.shortest, copy)
        with self.assertRaises(ValueError):
            verify_order(self.pair.after, self.shortest, replace(copy, closed_services=0))

    def test_two_edit_boundary_by_independent_alignment(self):
        graph = rebuild(self.sheet)
        rng = Random(955)
        finish = solve(self.sheet).finish
        orders = [self.shortest, self.shortest[::-1], TARGET, self.shortest + "AA", self.shortest + "AAA"]
        for i in range(36):
            word = list(self.shortest)
            for _ in range(i % 5 + 1):
                j = rng.randrange(len(word))
                op = rng.randrange(3)
                if op == 0:
                    word[j] = rng.choice(DESKS)
                elif op == 1:
                    word.pop(j)
                else:
                    word.insert(j, rng.choice(DESKS))
            orders.append("".join(word))
        for order in orders:
            self.assertEqual(near(order, finish), aligned(graph, order))

    def test_shortcuts(self):
        self.assertIsNone(beam(self.sheet, 1))
        route = beam(self.sheet, 64)
        self.assertEqual(evaluate(self.sheet, f"MOVE {route}").decision, "pass")

    def test_wrong_start_or_digest(self):
        for keys in ((5, 5, 3, 4, 6), (1, 2, 3, 4), (True, 2, 3, 4, 5), (-1, 2, 3, 4, 5)):
            with self.assertRaises(ValueError):
                design(keys)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "manifest.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "wrong study digest"):
                verify(root, "0" * 64)
