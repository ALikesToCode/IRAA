import base64
import hashlib
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import encode
from iraa.print_run.desk import Planner
from iraa.print_run.packets import orders
from iraa.print_run.practice import DEFAULT, LIMIT, dataset, main, render, replay


class PrintPracticeTests(unittest.TestCase):
    def setUp(self):
        data = dataset()
        self.record = {k: data[k] for k in ("format", "seed", "sample_sha256")}
        self.record["replies"] = [None] * 6

    def test_replay_preserves_unfinished_orders_and_invalid_replies(self):
        replies = self.record["replies"]
        self.assertEqual(set(replay(self.record)["pairs"].values()), {None})
        tasks = orders((DEFAULT,))
        replies[:] = [encode({"policy": Planner(t.press).optimum().rule}) for t in tasks]
        complete = replay(self.record)
        self.assertEqual(complete["pairs"], dict.fromkeys(("school", "district", "region"), True))
        replies[0] = '{"policy":"-","policy":"b"}'
        replies[1] = None
        result = replay(self.record)
        self.assertFalse(result["pairs"][tasks[0].size])
        self.assertIsNone(result["pairs"][tasks[1].size])
        self.assertTrue(result["scores"][0]["invalid"])

    def test_invalid_record_and_size_limits(self):
        for change in ({"replies": []}, {"seed": True}, {"unknown": 0}, {"sample_sha256": "bad"}):
            with self.assertRaises(ValueError):
                replay(self.record | change)
        for raw in (False, 1, "", "🌱" * (LIMIT // 2 + 1)):
            self.record["replies"][0] = raw
            with self.assertRaises(ValueError):
                replay(self.record)
        for bad in (True, 2**53):
            with self.assertRaises(ValueError):
                dataset(bad)

    def test_rendered_document_and_script_pin(self):
        html = render()
        code = html.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + pin + "'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r"(?i)https?:|\bfetch\(|\.innerHTML")
        ids = re.findall(' id="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        data = json.loads(html.split('id="study">')[1].split("</script>")[0])
        self.assertEqual(data, dataset())
        self.assertEqual(
            [c["order"] + "\n" for c in data["cards"]], [t.document.decode() for t in orders((DEFAULT,))]
        )

    def test_file_creation_and_verification(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        with TemporaryDirectory() as folder, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            path = Path(folder) / "press.html"
            main(["--html", str(path)])
            main(["--verify", str(path)])
            with self.assertRaises(SystemExit):
                main(["--html", str(path)])
            path.write_text("edited")
            with self.assertRaises(SystemExit):
                main(["--verify", str(path)])
            path.write_text(encode(self.record))
            main(["--replay", str(path)])
