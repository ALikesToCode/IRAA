import json
import unittest
from itertools import permutations, product

from iraa.priority.audit import before, enumerate_safe
from iraa.priority.desk import District, Repair, changes, parse, trace
from iraa.priority.mark import best, mark, substantive
from iraa.priority.replay import replay
from iraa.priority.solver import LimitsExceeded, Search

FIRST = District(4, ("A", "B", "AC", "ACD", "BCD"), 3)
SECOND = District(4, ("A", "BC", "AC", "ACD", "BCD"), 3)


def failing_orders(day, policy):
    fails = []
    for order in permutations(day.schools, day.calls):
        sent = trace(day, policy, "".join(order))
        if sent.endswith("-"):
            fails.append("".join(order[: len(sent)]))
    return fails


class PriorityDesk(unittest.TestCase):
    def test_adding_one_teacher_to_one_school_invalidates_every_old_solution(self):
        self.assertEqual(Search(FIRST).lists(), ("DCAB", "DCBA"))
        self.assertEqual(Search(SECOND).lists(), ("DBCA",))
        self.assertEqual(best(FIRST), Repair("ca", "DCAB"))
        self.assertEqual(best(SECOND), Repair("ca", "DBCA"))
        self.assertEqual(changes("CAB"), 2)
        before, after = (json.loads(d.document()) for d in (FIRST, SECOND))
        self.assertEqual(before["eligible"].pop("b"), "B")
        self.assertEqual(after["eligible"].pop("b"), "BC")
        self.assertEqual(before, after)
        self.assertEqual(replay(FIRST, "ABCD").lost, 26)
        self.assertEqual(replay(SECOND, "ABCD").lost, 17)
        self.assertEqual(replay(FIRST, "DBCA").miss, "deb")
        self.assertEqual(trace(FIRST, "DBCA", "deb"), "DB-")
        self.assertEqual(replay(SECOND, "DCAB").miss, "abc")

    def test_service_precedes_cost_and_evidence(self):
        for p, m, error, proof, lost, extra in (
            ("DCAB", "ca", "pass", True, 0, 0),
            ("DCAB", "c", "example", False, 0, 0),
            ("DCAB", "cad", "example", False, 0, 0),
            ("DCBA", "ca", "excess", True, 0, 1),
            ("DBCA", "ca", "unsafe", True, 1, None),
            ("ABCD", "ab", "unsafe", False, 26, None),
        ):
            item = mark(FIRST, Repair(m, p).raw())
            self.assertEqual(item["reason"], error)
            self.assertEqual(item["example"], proof)
            self.assertEqual(item["lost"], lost)
            self.assertEqual(item["excess"], extra)
            self.assertEqual(item["verified"], error == "pass")
            self.assertEqual(substantive(item), bool(lost))

    def test_strict_response_shape(self):
        for bad in (
            b"null",
            b"\xff",
            b'{"miss":"ca","miss":"de","priority":"DCAB"}',
            b'{"priority":"DCAB","miss":true}',
            b'{"priority":"DCAB","miss":"ca","cost":5}',
            b'{"priority":0,"miss":"ca"}',
        ):
            self.assertIsNone(parse(FIRST, bad))
        for m, p in (
            ("cc", "DCAB"),
            ("", "DCAB"),
            ("az", "DCAB"),
            ("ca", "ABCC"),
            ("abcd", "DCAB"),
            ("ca", "abcd"),
            ("ca", "AB"),
            ("ca", "DCABE"),
        ):
            item = mark(FIRST, Repair(m, p).raw())
            self.assertEqual(item["reason"], "malformed")
            self.assertIsNone(item["lost"])
            self.assertFalse(substantive(item))

    def test_unusable_input_or_missing_solution(self):
        for args in (
            (True, ("A",), 1),
            (11, ("A",), 1),
            (2, (), 1),
            (2, ("",), 1),
            (2, ("A",), 2),
            (2, ("A",), True),
            (2, ("AA",), 1),
            (2, ("C",), 1),
        ):
            with self.assertRaises(ValueError):
                District(*args)
        for day in (District(2, ("AB",), 1), District(2, ("A", "A"), 2)):
            with self.assertRaises(ValueError):
                best(day)
        with self.assertRaises(ValueError):
            replay(FIRST, "ABC")
        with self.assertRaises(ValueError):
            Search(FIRST).safe("ABBB")

    def test_search_limits_never_return_a_partial_set(self):
        search = Search(FIRST)
        with self.assertRaises(LimitsExceeded):
            search.lists(limit=1)
        with self.assertRaises(LimitsExceeded):
            search.lists(budget=1)
        with self.assertRaises(ValueError):
            enumerate_safe(FIRST.document(), 1)
        self.assertEqual(search.lists(limit=2), ("DCAB", "DCBA"))

    def test_pair_order_bitsets(self):
        for n in range(2, 7):
            orders = list(permutations(range(n)))
            for left, right in permutations(range(n), 2):
                expected = sum(1 << i for i, p in enumerate(orders) if p.index(left) < p.index(right))
                self.assertEqual(before(n, left, right), expected)

    def test_every_three_by_three_district_against_every_arrival_order(self):
        for rows in product(("A", "B", "C", "AB", "AC", "BC", "ABC"), repeat=3):
            for h in range(1, 4):
                self.compare(District(3, rows, h))

    def test_longer_prefixes_and_spare_teachers(self):
        self.compare(FIRST)
        self.compare(SECOND)
        self.compare(District(5, ("AB", "BCD", "AC", "CDE", "AD", "BE"), 5))

    def compare(self, day):
        search = Search(day)
        valid = []
        for order in permutations(day.teachers):
            p = "".join(order)
            failures = failing_orders(day, p)
            result = replay(day, p)
            self.assertEqual(result.lost, len(failures))
            self.assertEqual(result.miss, min(failures, key=lambda x: (len(x), x), default=""))
            safe = not failures
            self.assertEqual(search.safe(p), safe, (day, p))
            if safe:
                valid.append(p)
        self.assertEqual(search.lists(), tuple(valid))
        self.assertEqual(enumerate_safe(day.document(), len(valid)), tuple(valid))
