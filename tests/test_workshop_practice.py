import base64
import contextlib
import io
import json
import re
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import digest, encode
from iraa.workshop import practice
from iraa.workshop.audit import route
from iraa.workshop.desk import Desk
from iraa.workshop.grading import optimum


class WorkshopPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = practice.dataset()
        cls.jobs = practice._jobs(practice.DEFAULT)
        cls.lines = [
            [" ".join(line) for line in route(Desk(job), optimum(job.area).choices[-1])]
            for _, job in cls.jobs
        ]

    def record(self):
        return {
            **{k: self.data[k] for k in ("format", "seed", "sample_sha256")},
            "commands": [r.copy() for r in self.lines],
        }

    def test_single_file_pins_code_and_contains_no_private_locations(self):
        markup = practice.render()
        self.assertNotRegex(markup, r"https?://|/home/|node:delegated|thread:delegated|fetch\(|innerHTML")
        self.assertIn("default-src 'none'", markup)
        code = markup.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + pin + "'", markup)
        data = json.loads(markup.split('id="study">')[1].split("</script>")[0])
        self.assertEqual(data, self.data)
        self.assertEqual(data.pop("sample_sha256"), digest(data))
        self.assertEqual(len(data["jobs"]), 8)
        for card, (_, job) in zip(data["jobs"], self.jobs, strict=True):
            self.assertEqual(card["opening"], practice.OPENING + Desk(job).brief)
            self.assertNotIn(card["example"], card["opening"])
            self.assertEqual(card["sheets"], job.area.sheets())

    def test_saved_commands_recompute_instead_of_trusting_a_score(self):
        record = self.record()
        result = practice.replay(record)
        self.assertTrue(all(result["pairs"].values()))
        self.assertEqual(sum(s["verified"] for s in result["scores"]), 8)
        record["commands"][0] = []
        record["commands"][3].insert(0, "reserve A")
        data = practice.replay(record)
        self.assertEqual(sum(data["pairs"].values()), 2)
        self.assertEqual(data["scores"][0]["failure"], "incomplete")
        self.assertEqual(data["scores"][3]["failure"], "unsafe")
        with self.assertRaises(ValueError):
            practice.replay({**record, "verified": True})

    def test_reject_mixed_samples_overlong_and_extra_turns(self):
        record = self.record()
        for field, value in (
            ("seed", True),
            ("seed", 0),
            ("sample_sha256", "0" * 64),
            ("commands", "text"),
            ("commands", record["commands"][1:]),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                practice.replay({**record, field: value})
        for lines in (
            [""],
            ["  "],
            ["read\napprovals"],
            [7],
            ["α"],
            ["x" * 513],
            ["order"] * 29,
            [*self.lines[0], "receipt"],
        ):
            payload = self.record()
            payload["commands"][0] = lines
            with self.assertRaises(ValueError):
                practice.replay(payload)
        with self.assertRaisesRegex(ValueError, "representable"):
            practice.dataset(2**53)

    def test_cli_export_check_and_replay(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            target = Path(tmp, "desk.html")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(practice.main(["--html", str(target)]), 0)
                self.assertEqual(practice.main(["--html", str(target)]), 2)
                self.assertEqual(practice.main(["--verify", str(target)]), 0)
            self.assertEqual(len(set(output.getvalue().splitlines())), 1)
            target.write_bytes(b"other")
            self.assertEqual(practice.main(["--verify", str(target)]), 2)
            saved = Path(tmp, "saved.json")
            saved.write_text(encode(self.record()))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(practice.main(["--replay", str(saved)]), 0)
            self.assertEqual(json.loads(output.getvalue()), practice.replay(self.record()))
            self.assertFalse(re.search(r"schools|buses|report 1|quote ", output.getvalue()))
