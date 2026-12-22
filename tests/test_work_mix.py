import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path

from iraa.work_mix import measure

STOP = datetime.fromisoformat("2026-12-02T05:30:00+05:30")


class WorkMixTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "t3.db"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE orchestration_v2_projection_threads (
                    thread_id, project_id, title, payload_json, created_at, deleted_at
                );
                CREATE TABLE orchestration_v2_projection_runs (thread_id,requested_at);
            """)
            start = "2026-12-01T00:00:00.000Z"
            stop = "2026-12-02T00:00:00.000Z"
            for i, (kind, project, title) in enumerate(
                [
                    ("user", "alpha", "Private name: re-review and check the release"),
                    ("user", "alpha", "preview ownerships"),
                    ("user", "beta", "Hindi copy and roster"),
                    ("agent", "alpha", "Reviewer and permission checks"),
                    ("agent", "gamma", "Check CI"),
                    ("system", "hidden", "Review"),
                    ("user", "secret", "Deleted test"),
                    ("user", "secret", "No run"),
                    ("agent", "secret", "After end"),
                    ("agent", "secret", "Later runs only"),
                ]
            ):
                db.execute(
                    "INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?,?,?,?)",
                    (
                        i,
                        project,
                        title,
                        json.dumps({"createdBy": kind}),
                        stop if i == 8 else start,
                        stop if i == 6 else None,
                    ),
                )
                if i != 7:
                    db.executemany(
                        "INSERT INTO orchestration_v2_projection_runs VALUES(?,?)",
                        [(i, stop if i == 9 else start)] * 2,
                    )
            db.commit()

    def test_private_inputs_stay_local_and_each_eligible_thread_counts_once(self):
        before = self.path.read_bytes()
        result = measure(self.path, STOP, 1)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(result["start_inclusive"], "2026-12-01T00:00:00.000Z")
        self.assertEqual(result["end_exclusive"], "2026-12-02T00:00:00.000Z")
        user = result["user"]["all"]
        self.assertEqual((user["threads"], user["no_hits"]), (3, 1))
        self.assertEqual(user["tag_counts"]["review"], 1)
        self.assertEqual(user["coincidence"]["review_and_verify"], 1)
        self.assertEqual(result["user"]["without_largest"]["tag_counts"]["language"], 1)
        self.assertEqual(result["agent"]["all"]["tag_counts"]["verification"], 2)
        self.assertEqual(result["agent"]["without_largest"]["threads"], 0)
        self.assertNotRegex(json.dumps(result), "Private|secret|alpha|beta|gamma|reviewer and permission")

    def test_missing_database_is_never_created_and_time_boundaries_are_explicit(self):
        missing = self.path.with_name("absent")
        with self.assertRaises(FileNotFoundError):
            measure(missing, STOP)
        self.assertFalse(missing.exists())
        for stamp, days in [
            (STOP.replace(tzinfo=None), 1),
            (STOP.replace(microsecond=1), 1),
            (STOP, 0),
            (STOP, True),
        ]:
            with self.assertRaises(ValueError):
                measure(self.path, stamp, days)
