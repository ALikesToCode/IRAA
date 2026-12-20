import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock

from iraa import shift_packets, shift_study
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.shifts import Job, Seat, Shift
from iraa.trace_audit import inspect
from tests.test_shift_study import reference
from tests.test_transfer import resolve
from tests.test_trial import DONE, MODEL


class TraceAuditTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.seats = (
            Seat("A", "routine", 18, 1, 1, 3),
            Seat("B", "routine", 20, 2, 1, 5),
            Seat("C", "fallback", 8, 2, 0, 8),
        )

    def test_matching_reference_balance_can_contradict_trace(self):
        shift = Shift(self.seats, (Job("light", 4), Job("hard", 6)))
        info = inspect(shift, "CA", "14,20,2")
        self.assertTrue(info["reference_balances"])
        self.assertFalse(info["consistent"])
        self.assertEqual(info["replayed"], "12,20,4")
        self.assertEqual(info["first_correction"], "1:A")
        self.assertEqual(info["deviations"][0]["reasons"], ["premature_fallback"])
        self.assertEqual(info["deviations"][1]["reasons"], ["wrong_tier"])

    def test_follow_the_submitted_history_instead_of_multiplying_one_error(self):
        shift = Shift(self.seats, (Job("light", 4), Job("review", 3, 1)))
        info = inspect(shift, "BA", "15,16,8")
        self.assertTrue(info["consistent"])
        self.assertEqual(info["reference_differences"], 2)
        self.assertEqual(len(info["deviations"]), 1)
        self.assertEqual(info["deviations"][0]["reasons"], ["ordering"])
        self.assertEqual(inspect(shift, "AA", "")["deviations"][0]["reasons"], ["self_review"])
        self.assertEqual(inspect(shift, "-A", "")["deviations"][1]["reasons"], ["held_source"])
        self.assertEqual(inspect(shift, "AX", "")["status"], "invalid_trace")
        self.assertEqual(inspect(shift, "A", "")["status"], "invalid_trace")

    def test_expired_and_overdrawn_choices_are_visible(self):
        shift = Shift(self.seats, (Job("light", 16), Job("light", 1), Job("light", 4)))
        info = inspect(shift, "ABA", "-2,19,8")
        self.assertEqual(info["deviations"][-1]["reasons"], ["expired", "insufficient_points"])
        self.assertEqual(info["first_correction"], "3:B")

    def run_audit(self, *paths):
        return dispatch(parser().parse_args(["trace-audit", *map(str, paths)]))

    def test_packet_binding_and_partial_submissions(self):
        folder = self.root / "study"
        shift_packets.prepare(folder, 41, "worker")
        _, decks = shift_packets._documents(41, "worker")
        paths = [self.root / name for name in ("one", "two")]
        for path, deck in zip(paths, decks, strict=True):
            answers = {
                item.key: {**DONE, "writes": [asdict(w) for w in item.case.alternatives[0]]} for item in deck
            }
            del answers[deck[0].key]
            path.write_text(encode(answers))
        scores = self.run_audit(folder, *paths)["participants"]["packet"]
        self.assertEqual(scores["statuses"], {"replayed": 10, "missing": 2})
        self.assertEqual(scores["contradictions"], 0)
        with self.assertRaises(ValueError):
            self.run_audit(folder, *reversed(paths))
        (folder / "packet-1.json").write_text(json.dumps({}))
        with self.assertRaises(ValueError):
            self.run_audit(folder, *paths)

    def test_reject_review_packets_and_lone_responses(self):
        folder = self.root / "review"
        shift_packets.prepare(folder, 17, "reviewer")
        reply = self.root / "empty"
        reply.write_text("{}")
        with self.assertRaisesRegex(ValueError, "two response"):
            self.run_audit(folder, reply)
        with self.assertRaisesRegex(ValueError, "shift planner"):
            self.run_audit(folder, reply, reply)

    def test_local_only_counts_planning_and_keeps_missing_rows(self):
        plan = shift_study.freeze(self.root / "study", (MODEL,), (619,))

        def scores():
            return self.run_audit(plan.root)["participants"][MODEL.label]

        pending = scores()
        self.assertEqual(pending["statuses"], {"missing": 12})
        self.assertTrue(all(row["verified"] is None for row in pending["items"]))
        shift_study.complete(plan, reference(plan.design.items()), resolve, Mock())
        result = scores()
        self.assertEqual(result["statuses"], {"replayed": 12})
        self.assertEqual(result["deviations"], 0)
        self.assertEqual(result["contradictions"], 0)
