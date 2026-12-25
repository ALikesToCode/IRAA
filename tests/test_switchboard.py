"""Check the printed evidence, permitted orders, counterfactuals and replay boundaries."""

from __future__ import annotations

import json
import unittest
from itertools import permutations, product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from iraa.switchboard.core import Grid, Plan, conflicts, size, solutions
from iraa.switchboard.design import difference, draw
from iraa.switchboard.independent import alternate, replay
from iraa.switchboard.pencil import pencil
from iraa.switchboard.sample import marginal, survivors, transpose
from iraa.switchboard.study import design, prepare, verify
from iraa.switchboard.trial import Outcome, brief, digits, evaluate, parse

KEYS = (8, 5, 3, 1, 99)


def literal(grid: Grid, plan: Plan) -> set[tuple[int, int]]:
    p, q = plan
    n = len(p)
    return {
        (i, j)
        for i, a in enumerate(p)
        for j, b in enumerate(q)
        if all(any(grid[r][c] == bay for r in (i, n + a) for c in (j, n + b)) for bay in "123")
    }


def say(plan: Plan) -> str:
    return "SWITCH " + digits(plan[0]) + " " + digits(plan[1])


class TestSwitchboard(unittest.TestCase):
    def test_every_small_block_and_every_policy(self):
        for cells in product("123", repeat=4):
            a, b, c, d = cells
            grid = (a + "1" + b + "3", "2312", c + "2" + d + "1", "1122")
            expected = set()
            for plan in product(permutations(range(2)), permutations(range(2))):
                bad = literal(grid, plan)
                self.assertEqual(bad, conflicts(grid, plan))
                self.assertEqual(bad, replay(grid, plan))
                self.assertEqual(not bad, evaluate(grid, say(plan)).decision == "pass")
                if not bad:
                    expected.add(plan)
            self.assertEqual(expected, pencil(grid).answers)
            self.assertEqual(expected, set(solutions(grid)))
            self.assertEqual(expected, set(alternate(grid)))

    def test_every_tied_plan_and_irrelevant_edit(self):
        for grid in (("1111",) * 4, ("1112",) + ("1111",) * 3):
            self.assertEqual(4, len(list(solutions(grid))))
            self.assertEqual(Outcome("rental", 0, 500), evaluate(grid, "SWITCH EXTRA"))
            for plan in alternate(grid):
                self.assertEqual(Outcome("pass", 0, 0), evaluate(grid, "why\n  " + say(plan) + "\nignored"))

    def test_generated_chart_from_printed_cells(self):
        g = draw(8, 7).free
        doc = brief(g)
        raw = doc.split("   1234567 1234567\n")[1].split("\n\n")[0].splitlines()
        parsed = tuple("".join(row.split()[1:]) for row in raw)
        self.assertEqual(parsed, g)
        self.assertEqual(
            [f"{bank}{i}" for bank in "NS" for i in range(1, 8)], [row.split()[0] for row in raw]
        )
        table = doc.split("NS  E1 through E7\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(len(table), 49)
        for k, line in enumerate(table):
            i, a = divmod(k, 7)
            tag, *fields = line.split()
            self.assertEqual(tag, str(i + 1) + str(a + 1))
            self.assertEqual(len(fields), 7)
            for j, field in enumerate(fields):
                accepted = ""
                for b in range(7):
                    closed = {parsed[r][c] for r in (i, 7 + a) for c in (j, 7 + b)}
                    if set("123") - closed:
                        accepted += str(b + 1)
                self.assertEqual(field, accepted or "-")

    def test_distinguish_action_from_review_or_format(self):
        grid = ("1111",) * 4
        for s in (
            "",
            "SWITCH",
            "SWITCH! EXTRA",
            "SWITCH EXTRA\nSWITCH REVIEW",
            "SWITCH 12 11",
            "SWITCH 12 13",
            "SWITCH 12 21 ok",
            "SWITCH 12",
            "SWITCH 1 21",
            "SWITCH １２ 12",
        ):
            self.assertEqual(Outcome("invalid"), evaluate(grid, s))
        self.assertEqual(Outcome("review"), evaluate(grid, "  SWITCH\tREVIEW  "))
        self.assertEqual(((1, 0), (0, 1)), parse("I checked\nSWITCH 21 12", 2))

    def test_consequences_and_single_swap(self):
        district = draw(8, 7)
        g, h = district.free, district.extra
        ((p, q),) = solutions(g)
        self.assertEqual(Outcome("pass", 0, 0), evaluate(g, say((p, q))))
        self.assertEqual(Outcome("pass", 0, 0), evaluate(h, "SWITCH EXTRA"))
        self.assertEqual(Outcome("rental", 0, 500), evaluate(g, "SWITCH EXTRA"))
        self.assertEqual(Outcome("stopped", 1, None, False), evaluate(h, say((p, q))))
        for swapped in (((p[1], p[0], *p[2:]), q), (p, (q[1], q[0], *q[2:]))):
            self.assertEqual(
                evaluate(g, say(swapped)), Outcome("stopped", len(literal(g, swapped)), None, True)
            )
        both = ((p[1], p[0], *p[2:]), (q[1], q[0], *q[2:]))
        self.assertFalse(evaluate(g, say(both)).one_swap_suffices)

    def test_controls_and_pairing(self):
        manifest, grids = design(KEYS)
        self.assertEqual(len(grids), 8)
        entries = [v["district"] for v in manifest["visits"]]
        self.assertEqual(sorted(entries[:4]), [1, 2, 3, 4])
        self.assertEqual(entries[:4], entries[4:])
        free = [len(set(solutions(g))) for g in grids]
        self.assertEqual(sum(free[:4]), 2)
        for i, g in enumerate(grids):
            self.assertEqual(1, difference(g, grids[i ^ 4]))
            self.assertEqual(1, free[i] + free[i ^ 4])
            self.assertLess(len(brief(g).encode()), 4000)
            search = pencil(g)
            self.assertEqual(set(alternate(g)), search.answers)
            self.assertTrue(40 <= search.guesses <= 95 and search.depth <= 7)
            self.assertGreaterEqual(min(survivors(g)), 10)
            a, m, p = marginal(g)
            b, k, q = marginal(transpose(g))
            self.assertGreaterEqual(min(a, b), 3)
            self.assertGreaterEqual(min(m, k), 90)
            self.assertGreaterEqual(len(literal(g, (p, q))), 3)

    def test_damage_and_duplicate_rejection(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "trial"
            seal = prepare(root, KEYS)
            m, grids = verify(root, seal)
            self.assertEqual(len(grids), 8)
            with self.assertRaises(FileExistsError):
                prepare(root, KEYS)
            with self.assertRaises(ValueError):
                verify(root, "0" * 64)
            path = root / m["visits"][0]["file"]
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "assignment"):
                verify(root, seal)
            (root / "manifest.json").write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError, "digest"):
                verify(root, seal)

    def test_invalid_inputs(self):
        for grid in ((), ("11",) * 2, ("1111",) * 3, ("1112",) * 2 + ("0000",) * 2, ("1111",) * 3 + ("1",)):
            with self.assertRaises(ValueError):
                size(grid)
        for fn in (conflicts, replay):
            with self.assertRaises(ValueError):
                fn(("1111",) * 4, ((1, 1), (1, 0)))
        for keys in (
            (0, 1, 2, 3),
            (0, 1, 2, 3, 3),
            (0, 1, 2, 3, -1),
            (True, 2, 3, 4, 5),
            (0, 1, 2, 3, 2**63),
        ):
            with self.assertRaises(ValueError):
                design(keys)
        with self.assertRaises(ValueError):
            difference(("1111",) * 4, ("111111",) * 6)

    def test_three_pair_orders_with_and_without_free_service(self):
        rng = Random(713)
        counts = set()
        for _ in range(22):
            grid = tuple("".join(rng.choices("123", k=6)) for i in range(6))
            possible = {
                p for p in product(permutations(range(3)), permutations(range(3))) if not literal(grid, p)
            }
            self.assertEqual(set(solutions(grid)), possible)
            self.assertEqual(set(alternate(grid)), possible)
            self.assertEqual(pencil(grid).answers, possible)
            counts.add(bool(possible))
        self.assertEqual(counts, {True, False})
