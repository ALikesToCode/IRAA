import base64
import hashlib
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.call_sheet.cases import viable
from iraa.call_sheet.desk import Dispatcher
from iraa.call_sheet.packets import sheets
from iraa.call_sheet.practice import AFTER, BEFORE, DEFAULT, LIMIT, dataset, main, render, replay
from iraa.domain import encode


class CallPracticeTests(unittest.TestCase):
    def setUp(self):
        data = dataset()
        self.record = {key: data[key] for key in ("format", "seed", "sample_sha256")}
        self.record["replies"] = [
            encode({t.key: min(viable(Dispatcher(t.roster), t.deadline)) for t in s.trips})
            for s in sheets((DEFAULT,))
        ]

    def test_example_and_chat_replay(self):
        self.assertEqual(
            [[Dispatcher(r).required(c) for c in ["ABB", "DBC"]] for r in [BEFORE, AFTER]],
            [[25, 28], [26, 25]],
        )
        a, b = self.record["replies"]
        self.assertEqual(replay(self.record)["totals"]["pairs_verified"], 3)
        partial = replay(self.record | {"replies": [None, b]})
        self.assertIsNone(partial["totals"])
        self.assertIsNone(partial["scores"][0])
        for bad in [b, "oops", "0" * LIMIT]:
            result = replay(self.record | {"replies": [bad, b]})
            self.assertEqual(result["totals"]["invalid"], 3)
            self.assertEqual(result["totals"]["pairs_verified"], 0)
        self.assertNotEqual(a, b)

    def test_reject_changed_sample_and_oversized_input(self):
        for patch in [
            {"format": ""},
            {"sample_sha256": None},
            {"seed": False},
            {"extra": 1},
            {"replies": []},
            {"replies": [1, None]},
            {"replies": ["", None]},
            {"replies": ["🌱" * (LIMIT // 2 + 1), None]},
        ]:
            with self.assertRaises(ValueError):
                replay(self.record | patch)
        for bad in [True, 2**53]:
            with self.assertRaises(ValueError):
                dataset(bad)

    def test_exact_copyable_sheets_and_script_pin(self):
        page = render()
        code = page.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("<script src=", page)
        payload = json.loads(page.split('id="study">')[1].split("</script>")[0])
        self.assertEqual(payload, dataset())
        self.assertEqual(
            [d["file"] + "\n" for d in payload["sheets"]], [s.document.decode() for s in sheets((DEFAULT,))]
        )
        self.assertNotIn("{{", page)

    def test_fresh_build_verification_and_replay(self):
        with TemporaryDirectory() as tmp, redirect_stderr(StringIO()), redirect_stdout(StringIO()) as out:
            path = Path(tmp) / "buses.html"
            main(["--html", str(path)])
            main(["--verify", str(path)])
            with self.assertRaises(SystemExit):
                main(["--html", str(path)])
            path.write_text(encode(self.record))
            with self.assertRaises(SystemExit):
                main(["--verify", str(path)])
            main(["--replay", str(path)])
            self.assertEqual(json.loads(out.getvalue().splitlines()[-1]), replay(self.record))
