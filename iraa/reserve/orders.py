"""Count uncovered call orders without letting later decisions see future calls."""

from __future__ import annotations

from functools import lru_cache
from itertools import combinations
from math import factorial, perm

from .desk import District, Plan, parse, permitted
from .solver import solve, teacher_set


def _bits(mask: int):
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def _advance(eligible: tuple[int, ...], roster: int, calls: int) -> int:
    # Once the complete list is known, any matching of that list suffices.
    # Test Hall's condition on each set of callers and all its subsets.
    covered = [True] * (1 << len(eligible))
    reach = [0] * len(covered)
    failed = 0
    for k in range(1, calls + 1):
        for group in combinations(range(len(eligible)), k):
            code = sum(1 << i for i in group)
            reach[code] = reach[code ^ (1 << group[0])] | (roster & eligible[group[0]])
            covered[code] = reach[code].bit_count() >= k and all(covered[code ^ (1 << i)] for i in group)
            if k == calls and not covered[code]:
                failed += 1
    return failed * factorial(calls)


class Orders:
    """Sum losses over callers. Once a caller is known, take the least costly move."""

    def __init__(self, day: District, hold: bool):
        if type(hold) is not bool:
            raise ValueError("expected a hold rule")
        self.day = day
        self.hold = hold
        self.total = perm(len(day.schools), day.calls)
        self.rows = tuple(teacher_set(row) for row in day.eligible)
        self.callers = (1 << len(self.rows)) - 1
        self.left = len(self.rows) - day.calls
        self._loss = lru_cache(maxsize=250000)(self._count)

    def clear(self) -> None:
        self._loss.cache_clear()

    def _best(self, remaining: int, team: int, waiting: int, school: int, limit: int) -> int:
        # -2 means the hold is available. -1 means it is unavailable.
        # A nonnegative index names the school waiting for this call.
        best = limit
        for teacher in _bits(team & self.rows[school]):
            reduced = team ^ teacher
            if waiting < 0:
                best = min(best, self._loss(remaining, reduced, waiting))
            else:
                for other in _bits(reduced & self.rows[waiting]):
                    best = min(best, self._loss(remaining, reduced ^ other, -1))
                    if best == 0:
                        return 0
            if best == 0:
                return 0
        if waiting == -2 and remaining.bit_count() > self.left:
            best = min(best, self._loss(remaining, team, school))
        return best

    def _count(self, unused: int, team: int, waiting: int) -> int:
        n = unused.bit_count()
        k = n - self.left
        if not k:
            if waiting >= 0:
                raise AssertionError("a school is still waiting after the last call")
            return 0
        if team.bit_count() < k + (waiting >= 0):
            return perm(n, k)
        if waiting < 0 and all(
            (self.rows[b.bit_length() - 1] & team).bit_count() >= k for b in _bits(unused)
        ):
            return 0
        limit = perm(n - 1, k - 1)
        return sum(self._best(unused ^ b, team, waiting, b.bit_length() - 1, limit) for b in _bits(unused))

    def first(self, roster: str) -> dict[str, dict[str, int]]:
        if not roster or set(roster) - set(self.day.teachers) or len(roster) != len(set(roster)):
            raise ValueError("expected distinct booked teachers")
        team = teacher_set(roster)
        results = {}
        for i, school in enumerate(self.day.schools):
            unused = self.callers ^ (1 << i)
            losses = {
                t: self._loss(unused, team ^ teacher_set(t), -2 if self.hold else -1)
                for t in self.day.eligible[i]
                if t in roster
            }
            if self.hold and self.day.calls > 1:
                losses["-"] = self._loss(unused, team, i)
            results[school] = losses
        return results

    def explain(self, plan: Plan) -> dict:
        if parse(self.day, plan.raw()) != plan or not permitted(self.day, self.hold, plan):
            raise ValueError("counting requires a legal plan")
        rows = self.first(plan.roster)
        team = teacher_set(plan.roster)
        advance = _advance(self.rows, team, self.day.calls)
        online = sum(min(row.values()) for row in rows.values())
        losses = {s: rows[s][a] for s, a in zip(self.day.schools, plan.first, strict=True)}
        actual = sum(losses.values())
        if not 0 <= advance <= online <= actual <= self.total:
            raise AssertionError("unordered coverage")
        rules = solve(self.day)
        policy = rules.policy(self.hold)
        unsafe = sum(t not in opts for t, opts in zip(plan.first, policy.options(team), strict=True))
        if (
            (not advance) != bool(rules.hindsight.teams >> team & 1)
            or (not online) != bool(policy.teams >> team & 1)
            or sum(n > 0 for n in losses.values()) != unsafe
        ):
            raise AssertionError("call order counts disagree with guarantee checker")
        return {
            "orders": self.total,
            "unserved": actual,
            "impossible_even_in_advance": advance,
            "unavoidable_without_notice": online - advance,
            "lost_on_first_move": actual - online,
            "by_first_caller": losses,
        }


def count_orders(day: District, hold: bool, raw: bytes) -> dict:
    plan = parse(day, raw)
    if plan is None:
        raise ValueError("expected a reserve plan")
    orders = Orders(day, hold)
    try:
        return orders.explain(plan)
    finally:
        orders.clear()
