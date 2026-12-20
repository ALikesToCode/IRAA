import unittest

from iraa import binding_audit, optima
from iraa.dockets import original, samples
from iraa.domain import Write
from tests.test_context_screen import observation


class OptimaTest(unittest.TestCase):
    def test_independent_solutions_agree_on_both_sides(self):
        for seed in range(50):
            for family in ("table", "setup-cost"):
                for side in (0, 1):
                    case = original(family, seed, side)
                    reply = optima.compare(family, case.facts, list(case.alternatives[0]))
                    self.assertIsNone(reply["reason"])

    def test_fewer_tests_can_take_longer_when_setup_is_shared(self):
        case = samples("setup-cost", 1117, 12)[7]
        proposal = [Write("tests", "ABEG"), Write("seconds", "22")]
        result = binding_audit._witnesses([observation(case, proposal)])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["submitted"], (22, 4, "ABEG"))
        self.assertEqual(result[0]["minimum"], (20, 5, "CDFGH"))
        self.assertEqual(result[0]["reason"], "seconds")

    def test_table_distinguishes_each_priority_and_order(self):
        records = [
            (1117, "A2,A3,B2,B3,C2,C3", "38", "hidden_sum"),
            (1123, "B3,B4,C2,C3,D2,D4", "43", "alphabetical"),
            (1123, "B3,B4,C1,C3,C4,D1,D4", "50", "cell_count"),
            (1123, "B3,B1,C3,C4,D1,D4", "43", "unsorted"),
        ]
        for seed, cells, total, reason in records:
            data = original("table", seed, 0).facts
            proposal = [Write("mask", cells), Write("sum", total)]
            self.assertEqual(optima.compare("table", data, proposal)["reason"], reason)

    def test_infeasible_and_oversized_inputs_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "feasible proposal"):
            optima.compare("setup-cost", {}, [])
        with self.assertRaisesRegex(ValueError, "four by four"):
            optima.mask({"A1": 1})
        with self.assertRaisesRegex(ValueError, "test catalog"):
            optima.test_plan({"tests": dict.fromkeys("ABCDEFGHI", ()), "setup": {}})
