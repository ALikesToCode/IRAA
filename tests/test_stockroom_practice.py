import base64
import hashlib
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import encode
from iraa.stockroom.checks import independent
from iraa.stockroom.practice import DEFAULT, LIMIT, dataset, main, render, replay


def reference(sheet):
    result = {}
    for key, facts in json.loads(sheet["file"])["stockrooms"].items():
        audit = independent(facts)
        result[key] = (
            "keep"
            if not audit.examples
            else {
                "order": audit.examples[-1],
                "gates": next(k for k, (n, count) in audit.choices.items() if n and not count),
            }
        )
    return encode(result)


class PracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = dataset()
        cls.record = {key: data[key] for key in ("format", "seed", "sample_sha256")}
        cls.answers = [reference(s) for s in data["sheets"]]

    def test_replay_requires_both_chats(self):
        a, b = self.answers
        self.assertEqual(replay(self.record | {"replies": [a, b]})["totals"]["pairs_verified"], 2)
        self.assertEqual(replay(self.record | {"replies": [b, a]})["totals"]["invalid"], 4)
        partial = replay(self.record | {"replies": [None, b]})
        self.assertIsNone(partial["totals"])
        self.assertIsNone(partial["scores"][0])
        self.assertTrue(all(r["verified"] for r in partial["scores"][1]))
        self.assertEqual(replay(self.record | {"replies": [a, "{"]})["totals"]["invalid"], 2)

    def test_reject_unrelated_or_oversized_saves(self):
        for bad in [[], [None, 42], ["", "{}"], ["📚" * (LIMIT // 2 + 1), None], {}]:
            with self.assertRaises(ValueError):
                replay(self.record | {"replies": bad})
        for field in [{"seed": True}, {"format": "other"}, {"sample_sha256": "wrong"}, {"extra": True}]:
            with self.assertRaises(ValueError):
                replay(self.record | {"replies": self.answers} | field)
        for seed in [13201, True, 2**53]:
            with self.assertRaises(ValueError):
                dataset(seed)

    def test_standalone_page_and_script_pin(self):
        html = render()
        self.assertEqual(html.encode(), Path("examples/stockroom.html").read_bytes())
        script = html.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + pin + "'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("fetch(", html)
        self.assertNotIn("{{", html)
        self.assertEqual(str(DEFAULT), str(self.record["seed"]))

    def test_command_replays_and_refuses_changed_page(self):
        with TemporaryDirectory() as d, redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
            p = Path(d) / "replies.json"
            p.write_text(encode(self.record | {"replies": self.answers}))
            main(["--replay", str(p)])
            self.assertEqual(json.loads(out.getvalue())["totals"]["pairs_verified"], 2)
            page = Path(d) / "example.html"
            main(["--html", str(page)])
            main(["--verify", str(page)])
            page.write_text("different")
            with self.assertRaises(SystemExit):
                main(["--verify", str(page)])
            with self.assertRaises(SystemExit):
                main(["--html", str(page)])
            self.assertEqual(page.read_text(), "different")
