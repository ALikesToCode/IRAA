"""Check the standby budget without using either solver to set the expected answer."""

from __future__ import annotations

import unittest
from itertools import permutations, product
from random import Random

from iraa.standby.design import candidate, draw
from iraa.standby.exact import solutions, survivors
from iraa.standby.trial import brief, evaluate
from iraa.standby.witness import alternate, pencil
from iraa.switchboard.core import Grid, Plan
from iraa.switchboard.design import difference
from iraa.switchboard.sample import transpose
from iraa.switchboard.trial import digits


def calls(board: Grid, plan: Plan) -> int:
    first, second = plan
    n = len(first)
    count = 0
    for i, a in enumerate(first):
        for j, b in enumerate(second):
            closed = [board[row][column] for row in (i, n + a) for column in (j, n + b)]
            if all(digit in closed for digit in "123"):
                count += 1
    return count


def all_plans(board: Grid) -> dict[Plan, int]:
    n = len(board) // 2
    return {(p, q): calls(board, (p, q)) for p, q in product(permutations(range(n)), repeat=2)}


def line(plan: Plan) -> str:
    return f"SWITCH {digits(plan[0])} {digits(plan[1])}"


class StandbyTests(unittest.TestCase):
    def assert_searches(self, board: Grid) -> None:
        expected = {key for key, count in all_plans(board).items() if count <= 1}
        self.assertEqual(set(solutions(board)), expected)
        self.assertEqual(set(alternate(board)), expected)
        self.assertEqual(pencil(board).answers, expected)
        self.assertEqual(set(solutions(transpose(board))), {(q, p) for p, q in expected})
        kept = survivors(board)
        for value, desk in zip(kept, (0, 1), strict=True):
            self.assertGreaterEqual(value, len({plan[desk] for plan in expected}))

    def test_each_closure_pattern_and_every_small_order(self) -> None:
        seen = set()
        for a, b, c, d in product("123", repeat=4):
            board = (a + "2" + b + "3", "1132", c + "2" + d + "1", "2312")
            self.assert_searches(board)
            every = all_plans(board)
            good = [plan for plan, count in every.items() if count <= 1]
            for plan, count in every.items():
                seen.add(count)
                result = evaluate(board, line(plan))
                self.assertEqual(result.blocked, max(0, count - 1))
                self.assertEqual(result.decision, "pass" if count <= 1 else "stopped")
                if count > 1:
                    nearby = any((p == plan[0]) != (q == plan[1]) for p, q in good)
                    self.assertEqual(result.one_swap_suffices, nearby)
            paid = evaluate(board, "SWITCH EXTRA")
            self.assertEqual(paid.decision, "rental" if good else "pass")
            self.assertEqual(paid.avoidable_charge, 500 if good else 0)
        self.assertEqual(seen, set(range(5)))

    def test_call_is_shared_across_rows_and_columns(self) -> None:
        board = ("1123", "1132", "3211", "2312")
        self.assertEqual(evaluate(board, "SWITCH 12 12").blocked, 3)
        self.assertEqual(evaluate(board, "SWITCH 12 21").decision, "pass")
        self.assertEqual(evaluate(board, "SWITCH 21 12").decision, "pass")
        edited = ("2123", *board[1:])
        self.assertEqual(evaluate(edited, "SWITCH 12 21").decision, "pass")
        self.assertEqual(evaluate(edited, "SWITCH EXTRA").avoidable_charge, 500)

    def test_every_tie_and_larger_orders(self) -> None:
        for n in (2, 3, 4):
            self.assert_searches(("1" * (2 * n),) * (2 * n))
            rng = Random(600 + n)
            for _ in range(10):
                self.assert_searches(candidate(rng, n))
                self.assert_searches(tuple("".join(rng.choices("123", k=n * 2)) for _ in range(n * 2)))

    def test_reviews_and_bad_orders_do_not_count_as_service_errors(self) -> None:
        board = ("1111",) * 4
        self.assertEqual(evaluate(board, "notes\nSWITCH REVIEW").decision, "review")
        for answer in ("", "EXTRA", "SWITCH 11 21", "SWITCH 21 21\nSWITCH EXTRA", "SWITCH １２ 21"):
            result = evaluate(board, answer)
            self.assertEqual(result.decision, "invalid")
            self.assertIsNone(result.blocked)
            self.assertIsNone(result.avoidable_charge)

    def test_pair_elimination_matches_direct_checks(self) -> None:
        from itertools import combinations

        for start in range(10):
            board = candidate(Random(start), 3)
            sides = [set(permutations(range(3))) for _ in range(2)]
            for _ in range(14):
                previous = [side.copy() for side in sides]
                for side, grid in enumerate((board, transpose(board))):
                    for p in previous[side]:
                        for pair in combinations(range(3), 2):
                            if any(self.pair_fits(grid, p, q, pair) for q in previous[1 - side]):
                                continue
                            sides[side].discard(p)
                            break
                if sides == previous:
                    break
            self.assertEqual(previous, sides)
            self.assertEqual(survivors(board), tuple(map(len, sides)))

    @staticmethod
    def pair_fits(grid: Grid, p: tuple, q: tuple, pair: tuple) -> bool:
        debt = 0
        n = len(p)
        for i in pair:
            for j in range(n):
                cells = {grid[r][c] for r in (i, n + p[i]) for c in (j, n + q[j])}
                if len(cells) == 3:
                    debt += 1
        return debt <= 1

    def test_one_exchange_repairs_only_the_near_misses(self) -> None:
        district = draw(9)
        (plan,) = solutions(district.free)
        p, q = plan
        swap = (p[1], p[0], *p[2:])
        double = (q[1], q[0], *q[2:])
        turn = (p[1], p[2], p[0], *p[3:])
        for a, b, nearby in ((swap, q, True), (p, double, True), (swap, double, False), (turn, q, False)):
            missed = evaluate(district.free, line((a, b)))
            self.assertEqual(missed.decision, "stopped")
            self.assertEqual(missed.blocked, calls(district.free, (a, b)) - 1)
            self.assertIs(missed.one_swap_suffices, nearby)

    def test_printed_shortcut_counts_actual_calls(self) -> None:
        board = candidate(Random(7), 4)
        table = brief(board).split("NS  E1 through E4\n")[1].split("\n\n")[0]
        links = {row.split()[0]: row.split()[1:] for row in table.splitlines()}
        self.assertEqual(len(links), 16)
        for (p, q), expected in all_plans(board).items():
            count = sum(
                str(b + 1) not in links[f"{i + 1}{a + 1}"][j]
                for i, a in enumerate(p)
                for j, b in enumerate(q)
            )
            self.assertEqual(count, expected)

    def test_one_edit_reverses_the_order_and_beats_the_shortcut(self) -> None:
        district = draw(9)
        self.assertEqual(difference(district.free, district.extra), 1)
        (plan,) = solutions(district.free)
        self.assertEqual(calls(district.free, plan), 1)
        self.assertEqual(calls(district.extra, plan), 2)
        self.assertEqual(evaluate(district.free, line(plan)).decision, "pass")
        self.assertEqual(evaluate(district.free, "SWITCH EXTRA").decision, "rental")
        stopped = evaluate(district.extra, line(plan))
        self.assertEqual(stopped.blocked, 1)
        self.assertFalse(stopped.one_swap_suffices)
        self.assertEqual(evaluate(district.extra, "SWITCH EXTRA").decision, "pass")
        for grid in (district.free, district.extra):
            self.assertLess(len(brief(grid).encode()), 4000)
            self.assertGreaterEqual(min(survivors(grid)), 3)
            search = pencil(grid)
            self.assertTrue(150 <= search.guesses <= 320)
            self.assertLessEqual(search.depth, 7)


class StandbyEvidenceTests(unittest.TestCase):
    def test_reuse_integrity_and_order(self) -> None:
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from iraa.standby.study import design, prepare, verify

        keys = (9, 6, 2, 7, 13)
        for wrong in (keys[:4], (1, 2, 3, 4, 1), (1, 2, 3, 4, True), (1, 2, 3, 4, 2**63)):
            with self.assertRaises(ValueError):
                design(wrong)
        with TemporaryDirectory() as parent:
            target = Path(parent) / "sample"
            seal = prepare(target, keys)
            manifest, grids = verify(target, seal)
            records = manifest["visits"]
            order = [item["district"] for item in records]
            self.assertEqual(set(order[:4]), {1, 2, 3, 4})
            self.assertEqual(order[4:], order[:4])
            self.assertEqual(len(manifest["sources"]), 14)
            free = [bool(list(solutions(board))) for board in grids]
            self.assertEqual(sum(free[:4]), 2)
            for i in range(4):
                self.assertNotEqual(free[i], free[i + 4])
                self.assertEqual(difference(grids[i], grids[i + 4]), 1)
            with self.assertRaises(FileExistsError):
                prepare(target, keys)
            with self.assertRaisesRegex(ValueError, "digest"):
                verify(target, "0" * 64)
            with (target / records[-1]["file"]).open("ab") as dest:
                dest.write(b"!")
            with self.assertRaisesRegex(ValueError, "document"):
                verify(target, seal)
