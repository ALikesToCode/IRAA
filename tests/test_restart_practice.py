"""Compare the offline checker with both public development sheets."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from iraa.restart.design import draw
from iraa.restart.practice import main, render
from iraa.restart.trial import brief

PAGE = Path(__file__).resolve().parents[1] / "examples" / "restart.html"


class RestartPracticeTests(unittest.TestCase):
    def test_only_the_public_requests_and_their_tables(self):
        page = render()
        self.assertEqual(PAGE.read_bytes(), page.encode())
        data = page.split('<script type="application/json" id="study">', 1)[1].split("</script>", 1)[0]
        pair = draw(0)
        sheets = [
            {"body": brief(sheet), "columns": [list(col) for col in sheet.columns]}
            for sheet in (pair.before, pair.after)
        ]
        self.assertEqual(json.loads(data), {"sheets": sheets})

    def test_make_verify_and_refuse_changed_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            fresh = Path(directory) / "example.html"
            main(["--html", str(fresh)])
            main(["--verify", str(fresh)])
            self.assertEqual(fresh.read_bytes(), PAGE.read_bytes())
            changed = fresh.with_name("changed.html")
            changed.write_bytes(fresh.read_bytes() + b" ")
            for action in ("--verify", "--html"):
                with (
                    self.subTest(action=action),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as e,
                ):
                    main([action, str(changed)])
                self.assertEqual(e.exception.code, 2)
                self.assertEqual(changed.read_bytes(), PAGE.read_bytes() + b" ")
