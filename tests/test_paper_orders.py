"""Solve the printed exercises directly from the tables readers copy."""

import re
import unittest
from itertools import combinations, permutations, product
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
SHEETS = (DOCS / "PRACTICE_SHEETS.md").read_text(encoding="utf-8")
KEY = (DOCS / "PRACTICE_KEY.md").read_text(encoding="utf-8")
ORDERS = re.findall(r"## Order (\d+)\n\n```text\n(.*?)\n```", SHEETS, re.DOTALL)


def table(order, row):
    body = ORDERS[order - 1][1]
    return [line.split()[1:] for line in body.splitlines() if re.match(rf"(?:{row})\s", line)]


def answers(order):
    match = re.search(rf"\| {order} · ([^|]+)\|", KEY)
    if match is None:
        raise AssertionError(f"missing key for order {order}")
    return set(re.findall(r"`([^`]+)`", match[1]))


def free_plans(grid, allowed):
    half = len(grid) // 2
    for rows, cols in product(permutations(range(half)), repeat=2):
        calls = 0
        for i, j in product(range(half), repeat=2):
            corners = product((i, rows[i] + half), (j, cols[j] + half))
            calls += len({grid[r][c] for r, c in corners}) == 3
        if calls <= allowed:
            yield " ".join("".join(str(d + 1) for d in p) for p in (rows, cols))


def lowest_cost(rows):
    fees = {}
    for am, pm in product(permutations("ABCD"), repeat=2):
        cost = 0
        for (old_a, old_p, morning, afternoon, fee), a, p in zip(rows, am, pm, strict=True):
            if a not in morning or p not in afternoon or (a in "AB") == (p in "AB"):
                break
            cost += int(fee) * ((a != old_a) + (p != old_p))
        else:
            fees["ROTA " + "".join(am) + " " + "".join(pm)] = cost
    price = min(fees.values())
    return price, {k for k, v in fees.items() if v == price}


def workbook_orders(order):
    days, single = table(order, "Day|Absent")
    pairs, both = table(order, "Pair|Both")
    assert pairs == ["".join(p) for p in combinations(days, 2)]
    options = [list(map(set, combinations(range(5), int(n)))) for n in single]
    possible = set()
    for attendance in product(*options):
        if [len(a & b) for a, b in combinations(attendance, 2)] == list(map(int, both)):
            missed = [sum(i in people for people in attendance) for i in range(5)]
            possible.add(sum(n >= 3 for n in missed))
    return possible


class PaperOrders(unittest.TestCase):
    def test_each_prompt_changes_one_entry(self):
        self.assertEqual([int(n) for n, _ in ORDERS], list(range(1, 11)))
        for (_, a), (_, b) in zip(ORDERS[:5], ORDERS[5:], strict=True):
            self.assertEqual(sum(x != y for x, y in zip(a.split(), b.split(), strict=True)), 1)

    def test_every_switch_and_standby_plan(self):
        for n, calls in [(1, 0), (6, 0), (5, 1), (10, 1)]:
            grid = table(n, "[NS][1-3]")
            self.assertEqual(len(grid), 4 + 2 * calls)
            self.assertEqual(answers(n), set(free_plans(grid, calls)) or {"EXTRA"})

    def test_all_cheapest_rosters(self):
        for n in (3, 8):
            price, valid = lowest_cost(table(n, "[1-4]"))
            self.assertEqual(price, 500)
            self.assertEqual(answers(n), valid)

    def test_guaranteed_order(self):
        for n, expected in [(2, {1, 3}), (7, {2})]:
            needed = workbook_orders(n)
            self.assertEqual(needed, expected)
            self.assertEqual(answers(n), {str(max(needed))})

    def test_shuttle_fee_and_examples(self):
        for n, count in [(4, 3), (9, 4)]:
            rows = table(n, r"[A-G](?=\s+\d)")
            self.assertEqual(len(rows), 7)
            triples = list(combinations(range(7), 3))
            blocked = [t for t in triples if any(len({rows[r][c] for r in t}) == 3 for c in range(5))]
            # Seven rows fit three groups exactly when a triple can share a digit.
            self.assertEqual(4 if blocked == triples else 3, count)
            (example,) = answers(n)
            self.assertRegex(example, "^[1-4]{7}$")
            self.assertEqual(len(set(example)), count)
            self.assertFalse(any(len({example[r] for r in t}) == 1 for t in blocked))
