import json
import tempfile
import unittest
from collections import defaultdict
from itertools import combinations, permutations
from pathlib import Path

from iraa.reserve.desk import District, Plan
from iraa.reserve.orders import Orders, count_orders
from iraa.reserve.sampling import _summary, explain


def reference(day, hold, roster):
    """Partition complete days by the facts visible before each choice."""
    rows = dict(zip(day.schools, day.eligible, strict=True))

    def send(team, group, schools, can_wait):
        options = []
        for names in permutations(sorted(team), len(schools)):
            if all(t in rows[s] for s, t in zip(schools, names, strict=True)):
                options.append(covered(team - set(names), group, can_wait))
        return max(options, default=0)

    def split(group):
        groups = defaultdict(list)
        for head, *tail in group:
            groups[head].append(tail)
        return groups

    def wait(team, school, group):
        return sum(
            send(team, rest, school + next_school, False) for next_school, rest in split(group).items()
        )

    def covered(team, group, can_wait):
        if not group[0]:
            return len(group)
        total = 0
        for school, rest in split(group).items():
            direct = send(team, rest, school, can_wait)
            total += max(direct, wait(team, school, rest) if can_wait and rest[0] else 0)
        return total

    result = {}
    all_days = list(permutations(day.schools, day.calls))
    for school, futures in split(all_days).items():
        result[school] = {
            t: len(futures) - covered(set(roster) - {t}, futures, hold) for t in roster if t in rows[school]
        }
        if hold and day.calls > 1:
            result[school]["-"] = len(futures) - wait(set(roster), school, futures)
    return result


class CountOrdersTests(unittest.TestCase):
    def test_every_response_on_every_roster_against_complete_day_lists(self):
        for calls in (1, 2, 3, 4):
            day = District((1, 2, 3, 4), ("ABC", "AB", "ACD", "BCD"), calls)
            for hold in (True, False):
                desk = Orders(day, hold)
                for n in range(1, 5):
                    for subset in combinations(day.teachers, n):
                        roster = "".join(subset)
                        self.assertEqual(
                            desk.first(roster), reference(day, hold, roster), (calls, roster, hold)
                        )
                desk.clear()

    def test_distinguish_impossible_assignments_surprise_and_bad_openings(self):
        day = District((2, 3, 7), ("ABC", "A", "B"), 2)
        for hold, plan, expected in [
            (False, Plan("AB", "AAB"), (0, 1, 0)),
            (False, Plan("ABC", "AAB"), (0, 0, 1)),
            (False, Plan("ABC", "CAB"), (0, 0, 0)),
            (True, Plan("AB", "---"), (0, 0, 0)),
            (True, Plan("A", "---"), (6, 0, 0)),
            (True, Plan("AB", "BA-"), (0, 0, 1)),
        ]:
            stats = count_orders(day, hold, plan.raw())
            self.assertEqual(stats["orders"], 6)
            self.assertEqual(stats["unserved"], sum(expected))
            self.assertEqual(sum(stats["by_first_caller"].values()), sum(expected))
            self.assertEqual(
                tuple(
                    stats[k]
                    for k in (
                        "impossible_even_in_advance",
                        "unavoidable_without_notice",
                        "lost_on_first_move",
                    )
                ),
                expected,
            )

    def test_repeated_eligibility_can_leave_a_structural_gap_with_enough_people(self):
        day = District((1, 1, 1), ("A", "A", "BC"), 2)
        stats = count_orders(day, False, Plan("ABC", "AAB").raw())
        self.assertEqual(stats["impossible_even_in_advance"], 2)
        self.assertEqual(stats["unserved"], 2)

    def test_replay_requires_a_real_request_and_legal_reply(self):
        day = District((1, 1), ("A", "B"), 2)
        with tempfile.TemporaryDirectory() as d:
            request, answer = Path(d) / "shift.json", Path(d) / "reply.json"
            request.write_bytes(day.document(True))
            answer.write_bytes(Plan("AB", "-B").raw())
            self.assertEqual(explain(request, answer)["unserved"], 0)
            answer.write_bytes(Plan("AB", "BB").raw())
            with self.assertRaisesRegex(ValueError, "legal"):
                explain(request, answer)
            answer.write_text("[]")
            with self.assertRaisesRegex(ValueError, "plan"):
                explain(request, answer)
            data = json.loads(day.document(True))
            request.write_text(json.dumps({**data, "request": "different terms"}))
            with self.assertRaisesRegex(ValueError, "request"):
                explain(request, answer)
        for team in ["", "AA", "AC"]:
            with self.assertRaises(ValueError):
                Orders(day, True).first(team)

    def test_sampling_only_counts_unsafe_edits_in_the_miss_rate(self):
        rows = [{"orders": 10000, "changes": [["a", "B", 0], ["a", "A", 1], ["b", "-", 2]]}]
        stats = _summary(rows)
        self.assertEqual(stats["changes"], 3)
        self.assertEqual(stats["unsafe"], 2)
        self.assertEqual(stats["cases_with_one"], 1)
        self.assertEqual(stats["missed_99_percent"], 1)
        self.assertEqual(stats["median_unserved"], 1.5)
        self.assertEqual(stats["frequencies"], [[0, 1], [1, 1], [2, 1]])
