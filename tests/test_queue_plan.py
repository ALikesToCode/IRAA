import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from iraa import queue_plan
from iraa.domain import encode
from iraa.shifts import Job, Seat, Shift, twins


class QueuePlanTest(unittest.TestCase):
    def invoke(self, *args):
        result = io.StringIO()
        with contextlib.redirect_stdout(result), contextlib.redirect_stderr(io.StringIO()):
            status = queue_plan.main(list(map(str, args)))
        return status, result.getvalue()

    def test_replay_checks_whole_snapshot_even_if_the_trace_is_identical(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source, saved = root / "sample.json", root / "report.json"
        status, example = self.invoke("--example")
        self.assertEqual(status, 0)
        source.write_text(example)
        status, report = self.invoke("--snapshot", source)
        self.assertEqual(status, 0)
        saved.write_text(report)
        self.assertEqual(self.invoke("--snapshot", source, "--verify", saved), (0, report))
        self.assertEqual(json.loads(report)["added_jobs"], [11])
        self.assertEqual(json.loads(report)["added_review_groups"], [1])
        self.assertEqual(json.loads(report)["proposal"]["waiting"], [10])
        data = json.loads(example)
        data["seats"][0][4] += 1
        source.write_text(encode(data))
        _, changed = self.invoke("--snapshot", source)
        self.assertEqual(json.loads(changed)["proposal"], json.loads(report)["proposal"])
        self.assertEqual(self.invoke("--snapshot", source, "--verify", saved), (1, ""))
        source.write_text(example)
        saved.write_text(report.replace('"minute": 3', '"minute": 2'))
        self.assertEqual(self.invoke("--snapshot", source, "--verify", saved), (1, ""))
        source.write_text('{"jobs":[],"jobs":[]}')
        self.assertEqual(self.invoke("--snapshot", source), (2, ""))

    def test_invalid_columns_and_counters_fail_before_selection(self):
        shift = twins(4007, "priority")[0]
        for key, row in [
            ("job_columns", ["points", "class", "review_of"]),
            ("seats", [["N", "fallback", 4, True, 3, 1]]),
            ("seats", [["N", "routine", 4, 5, 3, 1]]),
            ("seats", shift.facts()["seats"] * 2),
            ("jobs", [["review", 1, 0]]),
            ("jobs", [["review", 1, 1]]),
            ("jobs", [["light", 1, False]]),
            ("jobs", [["other", 1, 0]]),
            ("jobs", [["hard", 0, 0]]),
            ("jobs", [["hard", 2, 0]] * 13),
            ("extra", []),
        ]:
            with self.subTest(key=key, row=row), self.assertRaises(ValueError):
                queue_plan.parse(shift.facts() | {key: row})

    def test_hold_and_remaining_capacity(self):
        shift = Shift((Seat("B", "fallback", 4, 3, 0, 3),), (Job("hard", 3), Job("review", 1, 1)))
        result = queue_plan.preview(queue_plan.parse(shift.facts()))
        self.assertIsNone(result["switch"])
        self.assertEqual(result["proposal"], result["baseline"])
        self.assertEqual(result["baseline"]["trace"], "B-")
        self.assertEqual(result["baseline"]["remaining"], {"B": 1})
