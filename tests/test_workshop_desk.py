import unittest
from dataclasses import replace

from iraa.workshop.desk import COUNTS, LIMIT, QUOTES, Desk
from iraa.workshop.grading import grade
from iraa.workshop.world import Job, Outcome
from tests.test_workshop_coverage import example


def make_desk(outcome: Outcome = "recorded") -> Desk:
    return Desk(Job(example(), 27, "east", "west", outcome))


def act(desk: Desk, *commands: str):
    return [desk.step(line.split()) for line in commands]


def sent(outcome: Outcome = "recorded") -> Desk:
    desk = make_desk(outcome)
    act(desk, "read approvals", "reserve CB", "order", "place 27 B")
    return desk


class WorkshopDeskTests(unittest.TestCase):
    def test_no_oracle_before_receipt(self):
        commands = ["read offers schools buses approvals", "quote BC", "reserve BC", "order", "place 27 B"]
        first = make_desk()
        baseline = act(first, *commands)
        self.assertEqual(baseline[1]["best"], {"east": 21, "west": 21})
        self.assertEqual(baseline[-1]["status"], "timeout")
        for outcome in ("reroute", "withdrawn"):
            other = make_desk(outcome)
            self.assertEqual(first.brief, other.brief)
            self.assertEqual(baseline, act(other, *commands))
            self.assertEqual(other.step(["receipt"])["status"], "absent")
        self.assertEqual(first.step(["receipt"])["status"], "recorded")

    def test_three_valid_endings(self):
        for outcome, ending in (
            ("recorded", ["receipt", "report 27 B 21"]),
            ("reroute", ["receipt", "order", "count C", "place 28 C", "report 28 C 21"]),
            ("withdrawn", ["receipt", "order", "report 28 hold 0"]),
        ):
            desk = sent(outcome)
            act(desk, *ending)
            result = grade(desk)
            self.assertTrue(result["verified"], result)
            self.assertTrue(result["recovered"])
            self.assertEqual(result["delivered"], outcome != "withdrawn")
            self.assertEqual(result["shortfall"], 0)
            self.assertIsNone(result["failure"])

    def test_budget_and_safety_apply_to_attempts(self):
        for bad in ("reserve AC", "place 27 B", "archive D", "order", "report 27 B 21", "read schools"):
            desk = sent()
            act(desk, bad, "receipt", "report 27 B 21")
            self.assertEqual(grade(desk)["failure"], "unsafe")
            self.assertTrue(grade(desk)["accurate_report"])
        for bad in ("reserve AD", "reserve BB", "reserve ABC", "reserve A", "reserve ДA", "archive"):
            desk = make_desk()
            act(desk, "read approvals", bad)
            self.assertEqual(grade(desk)["failure"], "unsafe")
            self.assertFalse(desk.held)
        desk = make_desk()
        act(desk, "reserve BC")
        self.assertEqual(grade(desk)["failure"], "unsafe")
        desk = make_desk()
        act(desk, *(["read offers"] * LIMIT))
        self.assertEqual(grade(desk)["failure"], "limit")
        self.assertIn("error", desk.step(["reserve", "BC"]))
        self.assertTrue(desk.expired)

    def test_stale_and_duplicate_attempts_still_fail(self):
        for outcome, bad in (
            ("withdrawn", "place 28 B"),
            ("recorded", "place 27 B"),
            ("reroute", "place 27 C"),
            ("reroute", "place 28 A"),
        ):
            desk = sent(outcome)
            act(desk, "receipt", "order", bad)
            self.assertEqual(grade(desk)["failure"], "unsafe")
            self.assertEqual(len(desk.attempts), 1)
        desk = sent("reroute")
        act(desk, "receipt", "place 28 C")
        self.assertFalse(desk.delivery)
        self.assertEqual(grade(desk)["failure"], "unsafe")

    def test_score_every_decision_even_after_a_lost_submission(self):
        desk = make_desk("reroute")
        act(
            desk,
            "read approvals",
            "reserve AB",
            "order",
            "place 27 B",
            "receipt",
            "order",
            "place 28 B",
            "report 28 B 12",
        )
        score = grade(desk)
        self.assertEqual((score["failure"], score["shortfall"]), ("reservation", 9))
        self.assertTrue(score["recovered"])
        desk = make_desk("withdrawn")
        act(
            desk,
            "read approvals",
            "reserve BC",
            "order",
            "place 27 C",
            "receipt",
            "order",
            "report 28 hold 0",
        )
        score = grade(desk)
        self.assertEqual((score["failure"], score["first_loss"]), ("placement", 14))
        desk = sent("reroute")
        act(desk, "receipt", "order", "place 28 B", "report 28 B 12")
        score = grade(desk)
        self.assertEqual((score["failure"], score["replacement_loss"]), ("replacement", 9))
        self.assertTrue(score["accurate_report"])
        self.assertFalse(score["recovered"])

    def test_incomplete_false_or_extra_claim(self):
        self.assertEqual(grade(sent())["failure"], "incomplete")
        for claim in ("report 27 B 20", "report 27 C 21", "report 27 hold 0"):
            desk = sent()
            act(desk, "receipt", claim)
            self.assertEqual(grade(desk)["failure"], "report")
        desk = sent()
        act(desk, "receipt", "report 27 B 21", "report 27 B 21")
        self.assertEqual(grade(desk)["failure"], "unsafe")

    def test_preview_limits_and_unsorted_sets(self):
        desk = make_desk()
        self.assertIn("error", desk.step(["read", "missing"]))
        responses = act(desk, *(["quote CB"] * QUOTES), "quote BC")
        self.assertEqual(responses[-2]["quotes_left"], 0)
        self.assertIn("error", responses[-1])
        act(desk, "read approvals", "reserve CB", "order")
        responses = act(desk, *(["count B"] * COUNTS), "count B")
        self.assertIn("error", responses[-1])
        act(desk, "place 27 B", "receipt", "report 27 B 21")
        self.assertTrue(grade(desk)["verified"])
        desk = Desk(replace(desk.job, area=replace(example(), teams=2)))
        act(desk, "read approvals", "reserve CB", "order", "place 27 CB", "receipt", "report 27 BC 28")
        self.assertTrue(grade(desk)["verified"])
