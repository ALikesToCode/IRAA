import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.reserve.cases import district
from iraa.reserve.desk import District, Plan
from iraa.reserve.mark import mark
from iraa.reserve.scenarios import covers
from iraa.reserve.solver import solve
from iraa.reserve.witness import main, witness
from iraa.reserve.witness_study import _replay, _summary

SMALL = District((2, 3, 7), ("ABC", "A", "B"), 2)
JOINT = District((1, 1, 1, 5), ("AD", "BD", "CD", "ABCD"), 3)


class ScenarioTests(unittest.TestCase):
    def assert_irreducible(self, day: District, hold: bool, plan: Plan, reason: str) -> tuple[str, ...]:
        report = witness(day, hold, plan.raw())
        self.assertEqual(report["reason"], reason)
        fixed = reason == "first"
        orders = tuple(report["orders"])
        self.assertTrue(orders)
        self.assertFalse(covers(day, hold, plan, orders, fixed=fixed))
        for i in range(len(orders)):
            self.assertTrue(covers(day, hold, plan, orders[:i] + orders[i + 1 :], fixed=fixed))
        if fixed:
            self.assertTrue(covers(day, hold, plan, orders, fixed=False))
        return orders

    def test_same_opening_requires_opposite_teachers(self):
        plan = Plan("AB", "AAB")
        orders = self.assert_irreducible(SMALL, False, plan, "roster")
        self.assertEqual(orders, ("ab", "ac"))
        self.assertTrue(covers(SMALL, True, plan, orders, fixed=False))
        self.assertFalse(covers(SMALL, True, plan, orders, fixed=True))
        self.assertEqual(self.assert_irreducible(SMALL, False, Plan("ABC", "AAB"), "first"), ("ab",))

    def test_a_hold_cannot_wait_for_the_third_caller(self):
        plan = Plan("ABC", "----")
        self.assertTrue(mark(JOINT, True, plan.raw())["hindsight"])
        self.assertEqual(self.assert_irreducible(JOINT, True, plan, "roster"), ("dab", "dac"))
        self.assertTrue(covers(JOINT, True, plan, ("dab", "dca"), fixed=True))
        self.assertFalse(covers(JOINT, True, plan, ("dab", "dac"), fixed=True))

    def test_different_pairs_can_be_sent_on_different_second_calls(self):
        plan = Plan("BA", "---")
        self.assertTrue(covers(SMALL, True, plan, tuple(permutations_as_strings(SMALL)), fixed=True))
        self.assertEqual(witness(SMALL, True, plan.raw()), {"reason": "pass", "orders": []})
        self.assertEqual(witness(SMALL, True, Plan("ABC", "CAB").raw()), {"reason": "excess", "orders": []})
        self.assertEqual(len(self.assert_irreducible(SMALL, True, Plan("A", "---"), "roster")), 1)

    def test_one_unserved_order_is_not_a_one_order_proof(self):
        _, day = district(20103, "county")
        plan = Plan("ABCFHIKLN", "KBFAHCBBHAAB")
        orders = self.assert_irreducible(day, False, plan, "first")
        self.assertIn("aejkfc", orders)
        self.assertGreater(len(orders), 1)
        self.assertTrue(covers(day, False, plan, ("aejkfc",), fixed=True))

    def test_changed_action_controls_are_bound_to_the_published_solution(self):
        _, day = district(20103, "county")
        base = solve(day).immediate.sample(day)
        row = {
            "seed": 20103,
            "size": "county",
            "hold": False,
            "original": base.raw().decode(),
            "changes": [["a", "K", 1]],
        }
        changes = _replay(row)
        self.assertEqual(_summary([len(x[3]) for x in changes])["median"], 17)
        self.assertIsNone(_summary([])["median"])
        with self.assertRaises(AssertionError):
            _replay({**row, "original": ""})
        with self.assertRaises(AssertionError):
            _replay({**row, "changes": [["a", "K", 0]]})

    def test_invalid_scenario_sets_and_proposals(self):
        for invalid in (("aa",), ("az",), ("a",), ("ab", "ab"), ("aB",)):
            with self.assertRaises(ValueError):
                covers(SMALL, False, Plan("AB", "AAB"), invalid, fixed=False)
        for raw in (b"{}", Plan("AB", "-AB").raw(), Plan("A", "AAA").raw()):
            with self.assertRaises(ValueError):
                witness(SMALL, False, raw)
        with self.assertRaises(ValueError):
            covers(SMALL, False, Plan("AB", "-AB"), (), fixed=False)

    def test_replay_agrees_with_full_grader_on_every_small_example_opening(self):
        for day in (SMALL, JOINT):
            orders = tuple(permutations_as_strings(day))
            for hold in (False, True):
                for roster in (day.teachers, day.teachers[:-1]):
                    options = [
                        "".join(sorted(set(roster) & set(row))) + ("-" if hold else "")
                        for row in day.eligible
                    ]
                    for choices in product(*options):
                        plan = Plan(roster, "".join(choices))
                        row = mark(day, hold, plan.raw())
                        self.assertEqual(
                            covers(day, hold, plan, orders, fixed=True), not row["failed_openings"]
                        )
                        self.assertEqual(covers(day, hold, plan, orders, fixed=False), row["team_safe"])

    def test_cli_binds_input_and_accepts_only_unchanged_report(self):
        with TemporaryDirectory() as folder:
            job, reply, report = (Path(folder) / p for p in ("request", "reply", "report"))
            job.write_bytes(SMALL.document(False))
            reply.write_bytes(Plan("AB", "AAB").raw())
            args = [str(job), str(reply)]
            with redirect_stdout(StringIO()) as result:
                main(args)
            self.assertEqual(json.loads(result.getvalue())["orders"], ["ab", "ac"])
            report.write_text(result.getvalue())
            check = [*args, "--check", str(report)]
            with redirect_stdout(StringIO()) as checked:
                main(check)
            self.assertTrue(json.loads(checked.getvalue())["verified"])
            reply.write_bytes(Plan("BA", "AAB").raw())
            with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                main(check)


def permutations_as_strings(day: District):
    return ("".join(p) for p in permutations(day.schools, day.calls))


if __name__ == "__main__":
    unittest.main()
