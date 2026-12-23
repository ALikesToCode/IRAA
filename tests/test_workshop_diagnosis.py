import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import encode
from iraa.workshop.diagnosis import diagnosis, reservation
from iraa.workshop.grading import grade
from iraa.workshop.journal import create, replay, submit
from iraa.workshop.report import report
from iraa.workshop.study import measurement, prepare, verify
from tests.test_workshop_desk import make_desk
from tests.test_workshop_study import SEED, operate


class WorkshopDiagnosisTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name) / "test"

    def run_shift(self, *commands: str):
        create(self.folder, make_desk().job)
        for line in ("start", "read approvals", *commands):
            submit(self.folder, line.split())
        desk, trace, steps = replay(self.folder)
        return {"result": grade(desk), "trace_sha256": trace, "steps": steps}

    def test_separate_best_known_plan_from_unseen_possibilities(self):
        row = self.run_shift("quote AC", "quote CA", "quote AD", "reserve AB", "quote BC")
        self.assertEqual(row["result"]["shortfall"], 9)
        info = reservation(self.folder, row)
        self.assertEqual(info["distinct_previews"], 1)
        self.assertTrue(info["better_preview"])
        self.assertFalse(info["previewed_optimum"])
        self.assertEqual((info["lost_to_choice"], info["lost_to_search"]), (4, 5))

    def test_all_loss_was_visible(self):
        row = self.run_shift("quote BC", "reserve AB")
        info = reservation(self.folder, row)
        self.assertTrue(info["previewed_optimum"])
        self.assertEqual((info["lost_to_choice"], info["lost_to_search"]), (9, 0))

    def test_choosing_an_unquoted_improvement(self):
        row = self.run_shift("quote AB", "reserve AC")
        info = reservation(self.folder, row)
        self.assertFalse(info["better_preview"])
        self.assertEqual((info["lost_to_choice"], info["lost_to_search"]), (0, 5))

    def test_no_quote_and_mutated_observation(self):
        row = self.run_shift("reserve AC")
        info = reservation(self.folder, row)
        self.assertFalse(info["valid_preview"])
        self.assertEqual((info["lost_to_choice"], info["lost_to_search"]), (0, 5))
        path = self.folder / "step-01.json"
        event = json.loads(path.read_bytes())
        event["response"] = {}
        path.write_text(encode(event))
        with self.assertRaisesRegex(ValueError, "changed after replay"):
            reservation(self.folder, row)

    def test_absent_reservation_is_not_a_zero_loss(self):
        row = self.run_shift("quote AB", "reserve AD")
        self.assertEqual(reservation(self.folder, row), {"reserved": False})

    def test_bind_complete_trials_and_report_same_shift_reliability(self):
        seal = prepare(self.folder, (SEED,), ("operator", "missing"), 2)["manifest_sha256"]
        _, assignments = verify(self.folder, seal)
        for job in assignments:
            if job.setting == "missing":
                continue
            retry = job.change == "stop" or (job.change == "fee" and job.trial == 1)
            operate(self.folder / job.key, job, retry=retry)
            measurement(
                self.folder,
                seal,
                job.key,
                completed=True,
                identity_confirmed=True,
                other_tools=0,
                elapsed_ms=120,
                output_tokens=90,
            )
        base = report(self.folder, seal)["settings"]
        data = diagnosis(self.folder, seal)
        operator = data["settings"]["operator"]
        self.assertTrue(operator["matched"])
        self.assertEqual(operator["evidence_sha256"], base["operator"]["evidence_sha256"])
        self.assertEqual(
            operator["repeats"],
            {
                "shifts": 8,
                "every_attempt": {"unsafe": 2, "mixed": 2, "passed": 4},
            },
        )
        for trial in operator["trials"].values():
            self.assertEqual(trial["reserved"], 8)
            self.assertEqual(trial["largest_loss"], 0)
        missing = data["settings"]["missing"]
        self.assertFalse(missing["matched"])
        self.assertEqual(missing["trials"], {"1": None, "2": None})
        self.assertIsNone(missing["repeats"])
        self.assertNotRegex(encode(data), r'"/|\b(?:command|approvals|buses|students|sites|brief|task)\b')
