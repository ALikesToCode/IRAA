import unittest
from dataclasses import replace
from itertools import product
from random import Random

from iraa.triage import CHECKS, PANELS, Desk, Replay, Solution, replay, solve
from iraa.triage_audit import audit, greedy, independent
from iraa.triage_cases import EDITS, SEEDS, SIZES, contrast, fixed_cost


def exhaustive(desk: Desk) -> Solution:
    """Tiny tables only. List every useful tree without pruning by cost."""

    def enumerate_trees(tickets):
        if len({office for _, office in tickets}) == 1:
            yield tickets[0][1]
            return
        for i in range(len(desk.minutes)):
            zero, one = ([r for r in tickets if r[0][i] == bit] for bit in "01")
            if zero and one:
                for a, b in product(enumerate_trees(zero), enumerate_trees(one)):
                    yield CHECKS[i] + a + b

    def path_cost(tree, bits):
        slots = 0
        charges = []
        for letter in tree:
            if slots:
                slots += 1 if letter in CHECKS else -1
            elif letter in CHECKS:
                index = CHECKS.index(letter)
                charges.append(index)
                slots = int(bits[index])
            else:
                panels = {desk.panels[k] for k in charges}
                return sum(desk.minutes[k] for k in charges) + sum(
                    desk.opening[PANELS.index(p)] for p in panels
                )
        raise ValueError("missing office")

    results = {}
    for tree in enumerate_trees(desk.tickets):
        costs = [path_cost(tree, bits) for bits, _ in desk.tickets]
        results[tree] = max(costs), sum(costs)
    best = min(results.values())
    return Solution(*best, tuple(sorted(t for t, v in results.items() if v == best)))


class SupportTests(unittest.TestCase):
    def setUp(self):
        self.desk = Desk(
            (3, 5, 1), "KKL", (1, 2, 3), (("000", "X"), ("010", "Y"), ("100", "Y"), ("101", "Z"))
        )

    def test_open_panel_charged_once_per_ticket_and_only_on_its_branch(self):
        self.assertEqual(replay(self.desk, "ABXYCYZ"), Replay((), (6, 6, 12, 12)))
        self.assertEqual(replay(self.desk, "ABXXCZZ"), Replay((1, 2), (6, 6, 12, 12)))
        self.assertEqual(replay(self.desk, "Y"), Replay((0, 3), (0, 0, 0, 0)))

    def test_illegal_or_unreachable_branch(self):
        for bad in (
            "",
            "AbXYCYZ",
            "ABXYCYZ ",
            "AAXYY",
            "AＸY",
            "A0Z",
            "A",
            "AX",
            "AXYZ",
            "DXZ",
            "ACXYY",
            "X" * 512,
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(replay(self.desk, bad))

    def test_bad_fact_table(self):
        for patch in (
            {"tickets": ()},
            {"tickets": (("110", "X"), ("110", "Z"))},
            {"panels": "QKL"},
            {"opening": (-1, 1, 2)},
            {"minutes": (1, 0, 1)},
            {"minutes": (1, True, 1)},
            {"tickets": (("102", "Y"),)},
            {"tickets": (("101", "XY"),)},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                replace(self.desk, **patch)

    def test_global_limit_can_make_a_slower_subtree_optimal(self):
        desk = Desk(
            (0, 0, 0),
            "KKKK",
            (4, 2, 1, 1),
            (("1011", "Y"), ("1111", "X"), ("0011", "X"), ("0000", "Y"), ("1101", "Z"), ("1000", "Z")),
        )
        local_best = replay(desk, "CAYZBAXYX")
        self.assertIsNotNone(local_best)
        assert local_best
        self.assertEqual(local_best.cost, (7, 32))
        self.assertFalse(local_best.wrong)
        self.assertEqual(solve(desk), Solution(7, 31, ("CDAYZZBAXYX",)))
        self.assertEqual(solve(desk), exhaustive(desk))

    def test_tied_checks_and_single_office(self):
        d = Desk((0, 0, 0), "KM", (1, 1), (("00", "X"), ("11", "Y")))
        self.assertEqual(solve(d), Solution(1, 2, ("AXY", "BXY")))
        only = replace(d, tickets=(("00", "X"), ("11", "X")))
        self.assertEqual(solve(only), Solution(0, 0, ("X",)))
        self.assertEqual(fixed_cost(only), 0)

    def test_small_cases_vs_exhaustive(self):
        rng = Random(503)
        for _ in range(60):
            rows = tuple((format(i, "04b"), rng.choice("XYZ")) for i in rng.sample(range(16), 6))
            desk = Desk((1, 0, 2), "KLMK", tuple(rng.choices([1, 2, 3], k=4)), rows)
            expected = exhaustive(desk)
            self.assertEqual(solve(desk), expected)
            self.assertEqual(independent(desk), expected)

    def test_complete_sample(self):
        checked = audit()
        self.assertEqual(len(checked), 24)
        self.assertEqual(sum(r["optimal_trees"] for r in checked), 64)
        self.assertTrue(all(r["fixed"] > r["worst"] for r in checked))
        for args in product(SEEDS, SIZES, EDITS):
            _, a, b = contrast(*args)
            self.assertFalse(a.solution.roots & b.solution.roots)
            self.assertEqual(a.desk.minutes, b.desk.minutes)
            self.assertEqual(a.desk.panels, b.desk.panels)

            def values(desk):
                return [*desk.opening, *(c for bits, office in desk.tickets for c in bits + office)]

            diff = [i for i, (x, y) in enumerate(zip(values(a.desk), values(b.desk), strict=True)) if x != y]
            self.assertEqual(len(diff), 1)
            i = diff[0] - 3
            kind = (
                "opening"
                if i < 0
                else "office"
                if i % (len(a.desk.minutes) + 1) == len(a.desk.minutes)
                else "reading"
            )
            self.assertEqual(kind, args[2])
            for policy in ("cheap", "balanced", "gain"):
                for table in (a, b):
                    result = replay(table.desk, greedy(table.desk, policy))
                    self.assertTrue(result and not result.wrong)
