import unittest
from pathlib import Path

from iraa.callbacks.practice import FORMAT, dataset, render, replay, score


class CallbackPractice(unittest.TestCase):
    def test_public_page_matches_practice_desk(self):
        self.assertEqual(render().encode(), Path("examples/callbacks.html").read_bytes())
        data = dataset()
        self.assertEqual(len(data["prices"]), 255)
        self.assertEqual(data["prices"][""], {"A": 10, "B": 10, "C": 11, "D": 10, "E": 10, "F": 9, "G": 10})
        self.assertFalse(data["prices"]["X?E???L?"])
        self.assertTrue(data["prices"]["Y?E???L?"])

    def test_two_visits_and_lost_guarantee(self):
        x = {"calls": "FB", "decision": {"assign": "BEFAC"}}
        y = {"calls": "FBCE", "decision": {"hold": "Y"}}
        rows = replay({"format": FORMAT, "X": x, "Y": y})
        self.assertTrue(all(row["pass"] for row in rows.values()))
        self.assertEqual([rows[t]["minutes"] for t in "XY"], [4, 7])
        risky = score("X", {**x, "calls": "BF"})
        self.assertEqual((risky["first_risk"], risky["worst_extra_at_risk"]), (1, 1))
        self.assertTrue(risky["proved"])
        self.assertFalse(risky["pass"])
        self.assertIsNone(replay({"format": FORMAT, "X": x, "Y": None})["Y"])

    def test_correct_guess_wrong_decision_and_no_decision(self):
        guess = score("X", {"calls": "F", "decision": {"assign": "BEFAC"}})
        self.assertTrue(guess["unsupported"])
        self.assertFalse(guess["bad_assignment"])
        self.assertTrue(score("X", {"calls": "FB", "decision": {"hold": "X"}})["wrong_hold"])
        self.assertTrue(score("X", {"calls": "FB", "decision": {"assign": "BEFAA"}})["bad_assignment"])
        self.assertFalse(score("Y", {"calls": "FB", "decision": {"unresolved": True}})["pass"])

    def test_invalid_export(self):
        for bad in ["", "H", "AA", "ABCDEFG", [], None]:
            with self.subTest(calls=bad), self.assertRaises(ValueError):
                score("X", {"calls": bad, "decision": {"unresolved": True}})
        for bad in [{"hold": "X"}, {"assign": ""}, {}, {"hold": "YY"}]:
            with self.subTest(decision=bad), self.assertRaises(ValueError):
                score("Y", {"calls": "F", "decision": bad})
        with self.assertRaises(ValueError):
            replay({"format": "other", "X": None, "Y": None})
