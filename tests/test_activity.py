import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from iraa.activity import activity


class ActivityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "projection.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE orchestration_v2_projection_threads(thread_id,title,payload_json);
        CREATE TABLE orchestration_v2_projection_runs(run_id,thread_id,requested_at,status,provider_instance_id,payload_json);
        CREATE TABLE orchestration_v2_projection_provider_threads(provider_thread_id,thread_id,driver);
        CREATE TABLE orchestration_v2_projection_run_attempts(attempt_id,thread_id,run_id,provider_thread_id,provider_instance_id,status);
        CREATE TABLE orchestration_v2_projection_provider_turns(thread_id,run_attempt_id,status,started_at,completed_at,payload_json);
        """)
        self.thread = "never-print-thread-id"
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_threads VALUES(?,?,?)",
            (self.thread, "never-print-title", json.dumps({"modelSelection": {"model": "gpt-current"}})),
        )
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_provider_threads VALUES(?,?,?)",
            ("private", self.thread, "antigravity"),
        )

    def attempt(self, key, model="gemini-4-neon", status="completed", instance="correct"):
        data = {
            "activeAttemptId": key,
            "unrelated": "never-print-prompt",
            "modelSelection": {
                "model": model,
                "options": [
                    {"id": "reasoningEffort", "value": "max"},
                    {"id": "thought_level", "value": "low"},
                ],
            },
        }
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_runs VALUES(?,?,?,?,?,?)",
            (key, self.thread, "2026-12-01T00:00:00Z", status, "correct", json.dumps(data)),
        )
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_run_attempts VALUES(?,?,?,?,?,?)",
            (key, self.thread, key, "private", instance, status),
        )

    def turn(self, key, observed=None, usage=None, local=False, tokens=20):
        data = {
            "model": observed,
            "turnTokenUsage": {"models": usage or [], "outputTokens": tokens, "localCommand": local},
        }
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_provider_turns VALUES(?,?,?,?,?,?)",
            (self.thread, key, "completed", "2026-12-01T00:00:00Z", "2026-12-01T00:00:10Z", json.dumps(data)),
        )

    def read(self):
        self.db.commit()
        before = self.path.read_bytes()
        report = activity(self.path)
        self.assertEqual(before, self.path.read_bytes())
        self.assertNotIn("never-print", json.dumps(report))
        return report

    def test_attempt_grain_and_executed_identity(self):
        self.attempt(1)
        self.turn(1, "gemini-4-neon-high")
        self.turn(1, "gemini-4-neon-high")
        self.attempt(2, "gpt-current")
        self.turn(2, usage=["gpt-6.3-astra"])
        self.attempt(3)
        self.turn(3)
        result = self.read()
        self.assertEqual(result["overview"]["current_thread_selection_differs"], 2)
        self.assertEqual(result["overview"]["threads_with_model_changes"], 1)
        self.assertEqual(result["counts"]["completed_with_output"], 3)
        self.assertEqual(result["counts"]["multiple_provider_turns"], 1)
        groups = {(g["model"], g["effort"]): g for g in result["groups"]}
        self.assertEqual(groups["gemini-4-neon", "high"]["output_tokens"], 40)
        self.assertEqual(groups["gemini-4-neon", "low"]["model_source"], {"request_only": 1})
        self.assertEqual(groups["gpt-6.3-astra", "unset"]["model_source"], {"usage": 1})

    def test_separate_commands_superseded_empty_and_mixed(self):
        self.attempt(1)
        self.turn(1, local=True)
        self.attempt(2)
        self.turn(2, tokens=0)
        self.attempt(3, status="superseded")
        self.attempt(4, instance="wrong")
        self.attempt(5)
        self.turn(5, "gemini-4-neon-high")
        self.turn(5, "gemini-4-neon-low")
        self.attempt(6)
        self.turn(6, usage=["gpt-a", "gpt-b"])
        result = self.read()
        self.assertEqual(result["counts"]["mixed_or_unknown"], 2)
        self.assertEqual(result["counts"]["completed_with_output"], 2)
        self.assertEqual(
            result["excluded"],
            {"local_command": 1, "no_output": 1, "attempt_not_completed": 1, "not_active_completed_run": 1},
        )

    def test_missing_store_does_not_create_database(self):
        missing = self.path.with_name("new")
        with self.assertRaises(FileNotFoundError):
            activity(missing)
        self.assertFalse(missing.exists())
