"""Check a one-in-665,280 miss with a second policy and explicit ordered replays."""

import unittest
from functools import cache
from itertools import permutations

from iraa.reserve.cases import district
from iraa.reserve.desk import District, Plan
from iraa.reserve.orders import count_orders
from iraa.reserve.solver import solve


def replay(day: District, plan: Plan) -> tuple[int, list[tuple[str, str]]]:
    rows = {s: frozenset(r) for s, r in zip(day.schools, day.eligible, strict=True)}
    openings = dict(zip(day.schools, plan.first, strict=True))
    schools = frozenset(rows)
    staff = frozenset(plan.roster)

    @cache
    def best(unseen: frozenset[str], team: frozenset[str]) -> int:
        if len(schools) - len(unseen) == day.calls:
            return 1
        return sum(choose(unseen, team, s)[0] for s in unseen)

    @cache
    def choose(unseen: frozenset[str], team: frozenset[str], s: str) -> tuple[int, str]:
        # The teacher code breaks ties. Neither argument includes the future order.
        moves = rows[s] & team
        if unseen == schools:
            moves = moves & {openings[s]}
        return max(((best(unseen - {s}, team - {t}), t) for t in moves), default=(0, ""))

    misses = []
    try:
        covered = best(schools, staff)
        for order in permutations(day.schools, day.calls):
            left, available = schools, staff
            for caller in order:
                _, teacher = choose(left, available, caller)
                if not teacher:
                    misses.append(("".join(order), caller))
                    break
                left, available = left - {caller}, available - {teacher}
        return covered, misses
    finally:
        best.cache_clear()
        choose.cache_clear()


class ReserveReplayTests(unittest.TestCase):
    def test_one_wrong_opening_can_cost_exactly_one_order(self):
        _, day = district(20103, "county")
        safe = Plan("ABCFHIKLN", "BBFAHCBBHAAB")
        self.assertEqual(solve(day).immediate.sample(day), safe)
        self.assertEqual(count_orders(day, False, safe.raw())["unserved"], 0)
        changed = Plan(safe.roster, "K" + safe.first[1:])
        stats = count_orders(day, False, changed.raw())
        covered, misses = replay(day, changed)
        self.assertEqual((covered, misses), (665279, [("aejkfc", "c")]))
        self.assertEqual(stats["orders"], covered + len(misses))
        self.assertEqual(stats["unserved"], 1)
        self.assertEqual(stats["impossible_even_in_advance"], 0)
        self.assertEqual(stats["unavoidable_without_notice"], 0)
        self.assertEqual(stats["lost_on_first_move"], 1)
        self.assertEqual(stats["by_first_caller"]["a"], 1)
