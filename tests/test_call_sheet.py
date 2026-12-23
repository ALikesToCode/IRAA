import unittest
from dataclasses import replace
from itertools import product

from iraa.call_sheet.checks import independent
from iraa.call_sheet.desk import Dispatcher, Roster

SHORT = Roster((1, 1, 1), "PQR", (("000", "X"), ("111", "Y")))
TOWN = Roster(
    (4, 6, 6, 6, 5, 4, 2),
    "CEDBFAA",
    (
        ("1000110", "X"),
        ("0100100", "Y"),
        ("0011101", "Z"),
        ("1001011", "X"),
        ("0100001", "Y"),
        ("1111010", "Z"),
    ),
)
REVISED = replace(TOWN, records=TOWN.records[:-1] + (("0111010", "Z"),))


class DispatchTests(unittest.TestCase):
    def test_every_second_call_tie_counts(self):
        planner = Dispatcher(SHORT)
        self.assertEqual(len(planner.reports), 8)
        self.assertEqual(planner.minimum(planner.all), 3)
        options = planner.openings()
        for first in "ABC":
            others = set("ABC") - {first}
            self.assertEqual(
                options[first].feasible(3), {first + a + b for a, b in product(others, repeat=2)}
            )
            self.assertFalse(options[first].feasible(2))

    def test_two_wrong_answers_can_come_from_one_office(self):
        sheet = Roster((1, 6, 1, 1), "PPQR", (("0000", "X"), ("1111", "Y")))
        planner = Dispatcher(sheet)
        self.assertEqual(planner.reports[0b0011], "X")
        self.assertNotIn(0b0101, planner.reports)
        self.assertEqual(planner.required("ACD"), 3)
        self.assertEqual(planner.required("ABB"), 9)
        self.assertEqual(planner.required("ACB"), 9)
        self.assertEqual(planner.required("BCD"), 8)

    def test_every_handoff_checked_against_independent_costs(self):
        for roster in [SHORT, TOWN, REVISED]:
            p = Dispatcher(roster)
            a = independent(roster.facts())
            self.assertEqual(p.minimum(p.all), a.fastest)
            options = p.openings()
            self.assertEqual({k: v.minimum for k, v in options.items()}, a.first)
            self.assertEqual(len(a.handoffs), len(roster.names) * (len(roster.names) - 1) ** 2)
            for calls, required in a.handoffs.items():
                with self.subTest(calls=calls):
                    self.assertEqual(p.required(calls), required)
                    self.assertIn(calls, options[calls[0]].feasible(required))
                    self.assertNotIn(calls, options[calls[0]].feasible(required - 1))
                    self.check_trace(p, calls, required)

    def check_trace(self, p, calls, required):
        result = p.trace(calls)
        steps = result["steps"]
        self.assertEqual(steps[0]["call"], calls[0])
        self.assertEqual(steps[1]["call"], calls[1 + steps[0]["reply"]])
        self.assertEqual(len({s["call"] for s in steps}), len(steps))
        left = required
        for step in steps:
            left -= step["minutes"]
            self.assertEqual(step["remaining"], left)
        self.assertEqual(left, 0)
        self.assertGreaterEqual(len(result["before_last"]), 2)
        self.assertEqual(len(result["final"]), 1)
        for key, seq in (("before_last", steps[:-1]), ("final", steps)):
            for route, witness in result[key].items():
                bits, truth = p.roster.records[witness["record"] - 1]
                self.assertEqual(truth, route)
                for step in seq:
                    i = p.roster.names.index(step["call"])
                    if bits[i] != str(step["reply"]):
                        self.assertEqual(p.roster.offices[i], witness["possible_stale"])

    def test_one_fact_forces_a_new_first_call_and_a_conditional_followup(self):
        a, b = (independent(roster.facts()) for roster in (TOWN, REVISED))
        self.assertEqual((a.fastest, b.fastest, a.fixed, b.fixed), (25, 25, 27, 26))
        self.assertEqual({k for k, t in a.handoffs.items() if t <= 25}, {"ABB", "ADB", "BAA", "BAD", "BAF"})
        self.assertEqual({k for k, t in b.handoffs.items() if t <= 25}, {"DBC", "DBF"})

    def test_even_a_complete_record_can_be_inconclusive(self):
        for g in ["PPQ", "PPP"]:
            sheet = replace(SHORT, offices=g)
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                Dispatcher(sheet)
            with self.assertRaisesRegex(ValueError, "no fixed list"):
                independent(sheet.facts())

    def test_reject_bad_sheet_and_handoff(self):
        for args in [
            {"minutes": (1, 2, False)},
            {"minutes": (0, 1, 2)},
            {"offices": "PX"},
            {"records": (("000", "X"), ("00a", "Z"))},
            {"records": (("000", "X"), ("000", "Y"))},
        ]:
            with self.assertRaises(ValueError):
                replace(SHORT, **args)
        for calls in ["ACC ", "ＡCC", "AAB", "ABA", "AB", "ABD", "xyz"]:
            with self.assertRaises(ValueError):
                Dispatcher(SHORT).required(calls)
