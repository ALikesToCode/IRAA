import json
import unittest
from functools import cache
from itertools import combinations, permutations
from typing import Literal

from iraa.reserve.desk import District
from iraa.reserve.notice import Record, _summarize, profile, with_notice
from iraa.reserve.solver import solve, teacher_set


def enumerated(day: District, hold: bool, after: int):
    """Enumerate named people, callers and assignments without the family solver."""
    people = frozenset(day.teachers)
    schools = frozenset(day.schools)
    lists = dict(zip(day.schools, day.eligible, strict=True))

    def plans(pool, callers):
        for names in permutations(sorted(pool), len(callers)):
            if all(t in lists[s] for s, t in zip(callers, names, strict=True)):
                yield "".join(names)

    @cache
    def win(pool, left, can_wait, pending):
        seen = len(schools) - len(left)
        if seen >= after or seen == day.calls:
            return all(
                any(plans(pool, pending + "".join(tail))) if tail or pending else True
                for tail in combinations(sorted(left), day.calls - seen)
            )
        return all(choices(pool, left, can_wait, pending, caller) for caller in left)

    def choices(pool, left, can_wait, pending, caller):
        remaining = left - {caller}
        actions = []
        for send in plans(pool, pending + caller):
            if win(pool - set(send), remaining, can_wait, ""):
                actions.append(send)
        if can_wait and len(schools) - len(remaining) < day.calls and win(pool, remaining, False, caller):
            actions.append("-")
        return "".join(actions)

    for n in range(len(people) + 1):
        for team in combinations(sorted(people), n):
            yield (
                teacher_set("".join(team)),
                tuple(choices(frozenset(team), schools, hold, "", caller) for caller in day.schools),
            )
    win.cache_clear()


class NoticeTests(unittest.TestCase):
    def test_every_first_action_with_and_without_a_pending_call(self):
        for calls in range(1, 5):
            day = District((1, 2, 3, 4, 5), ("ACE", "A", "ABC", "C", "BCDE"), calls)
            for h in range(1, calls + 1):
                for hold in (False, True):
                    rule = with_notice(day, hold, h)
                    for team, options in enumerated(day, hold, h):
                        self.assertEqual(rule.options(team), options, (calls, h, hold, team))
                        self.assertEqual(bool(rule.teams >> team & 1), all(options))
                    if h >= calls - 1:
                        self.assertEqual(rule, solve(day).policy(hold))

    def test_disclosing_after_a_hold_includes_the_unassigned_caller(self):
        day = District((2, 3, 7), ("ABC", "A", "B"), 2)
        immediate, flexible = (with_notice(day, h, 1) for h in (False, True))
        self.assertEqual(immediate.cost, 12)
        self.assertEqual(flexible.cost, 5)
        self.assertEqual(flexible.options(teacher_set("AB"))[0], "-")
        self.assertNotIn("-", flexible.options(teacher_set("A"))[0])

    def test_even_a_correct_price_and_sample_can_conceal_an_unsafe_tie(self):
        day = District((1,) * 5, ("BDE", "BD", "CE", "B", "ABCE"), 4)
        for hold, h in [(False, 1), (True, 2)]:
            self.assertEqual(profile(day, hold)[h - 1], {"guarantee": "some", "saving": 0, "sample": True})
            self.assertEqual(profile(day, hold)[-1]["guarantee"], "all")

    def test_no_relaxed_optimum_guarantees_service_when_the_price_is_lower(self):
        day = District((1,) * 5, ("ACE", "A", "ABC", "C", "BCDE"), 4)
        self.assertEqual(profile(day, True)[0], {"guarantee": "none", "saving": 1, "sample": False})
        self.assertEqual(with_notice(day, True, 1).teams, solve(day).hindsight.teams)
        single = District((3,), ("A",), 1)
        self.assertEqual(profile(single, True), [{"guarantee": "all", "saving": 0, "sample": True}])
        for n in json.loads("[0, 2, true, 1.5]"):
            with self.assertRaises(ValueError):
                with_notice(single, True, n)
        with self.assertRaises(ValueError):
            with_notice(single, json.loads("1"), 1)
        with self.assertRaises(ValueError):
            profile(District((1,), ("A", "A"), 2), True)

    def test_two_sides_can_only_pass_as_a_pair(self):
        levels: list[Literal["all", "some", "none"]] = ["all", "all", "none", "some", "some", "all"]
        rows: list[Record] = [
            {
                "seed": i // 2,
                "size": "town",
                "hold": bool(i % 2),
                "steps": [{"guarantee": g, "sample": g == "all", "saving": int(g == "none")}],
            }
            for i, g in enumerate(levels)
        ]
        result = _summarize(rows[::2] + rows[1::2])
        self.assertEqual(result["pairs"], 3)
        self.assertEqual(
            result["results"],
            [
                {
                    "after": 1,
                    "pairs_passed": 1,
                    "by_reply": {"all": 3, "some": 2, "none": 1},
                    "by_pair": {"all": 1, "some": 1, "none": 1},
                }
            ],
        )
