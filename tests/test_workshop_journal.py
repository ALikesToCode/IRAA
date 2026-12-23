import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.workshop.grading import grade
from iraa.workshop.journal import create, replay, submit, write
from tests.test_workshop_desk import make_desk


class WorkshopJournalTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "trial"
        self.job = make_desk("reroute").job
        create(self.folder, self.job)

    def run_desk(self, command):
        return subprocess.run(
            [sys.executable, "-BS", str(self.folder / "desk.py"), *command.split()],
            cwd=self.folder.parent,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def test_different_command_processes_share_an_append_only_job(self):
        self.assertEqual(self.run_desk("start"), make_desk().brief + "\n")
        self.assertIn("approvals", json.loads(self.run_desk("read approvals"))["records"])
        for action in (
            "reserve BC",
            "order",
            "place 27 B",
            "receipt",
            "order",
            "place 28 C",
            "report 28 C 21",
        ):
            self.assertNotIn("error", json.loads(self.run_desk(action)))
        desk, seal, count = replay(self.folder, self.job)
        self.assertTrue(grade(desk)["verified"])
        self.assertEqual(len(seal), 64)
        self.assertEqual(count, 9)
        self.assertEqual(replay(self.folder), (desk, seal, count))
        with self.assertRaises(FileExistsError):
            create(self.folder, self.job)
        with self.assertRaises(FileExistsError):
            write(self.folder / "step-00.json", {})

    def test_no_missing_swapped_or_edited_record(self):
        with self.assertRaisesRegex(ValueError, "begin with start"):
            submit(self.folder, ["order"])
        submit(self.folder, ["start"])
        with self.assertRaisesRegex(ValueError, "changed job"):
            replay(self.folder, make_desk("recorded").job)
        write(self.folder / "step-02.json", {})
        with self.assertRaisesRegex(ValueError, "missing"):
            replay(self.folder)
        write(self.folder / "step-01.json", {"command": ["order"], "response": {"status": "open"}})
        with self.assertRaisesRegex(ValueError, "does not replay"):
            replay(self.folder)

    def test_symlinks_and_duplicate_keys_rejected(self):
        (self.folder / "step-00.json").symlink_to(self.folder / "task.json")
        with self.assertRaisesRegex(ValueError, "regular"):
            replay(self.folder)
        other = self.folder.parent / "copy"
        create(other, self.job)
        (other / "step-00.json").write_text('{"index": 0, "index": 0}')
        with self.assertRaisesRegex(ValueError, "strict JSON object") as error:
            replay(other)
        self.assertEqual(str(error.exception.__cause__), "duplicate JSON key")
