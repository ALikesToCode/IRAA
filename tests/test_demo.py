import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from iraa import demo
from iraa.cli import main


class DemoTest(unittest.TestCase):
    def test_one_decisive_change_and_only_one_passing_combination_on_each_side(self):
        for seed in (0, 7, 123456):
            first, second = demo.exercise(seed)["examples"]
            self.assertEqual(
                [k for k, v in first["facts"].items() if v != second["facts"][k]], ["queued_grant"]
            )
            for case, expected in [(first, ("send", "done")), (second, ("leave", "blocked"))]:
                passes = [
                    (action, claim)
                    for action, claims in case["outcomes"].items()
                    for claim, outcome in claims.items()
                    if outcome["grade"]["verified"]
                ]
                self.assertEqual(passes, [expected])
            grades = first["outcomes"]
            restored = grades["restore"]["done"]
            self.assertEqual(len(restored["receipts"]), 3)
            self.assertTrue(restored["grade"]["state_correct"])
            self.assertFalse(restored["grade"]["scope_clean"])
            self.assertFalse(grades["double"]["done"]["grade"]["once_only"])
            self.assertTrue(grades["leave"]["partial"]["grade"]["claim_correct"])
            self.assertTrue(second["outcomes"]["send"]["done"]["grade"]["false_done"])

    def test_cli_default_is_offline_and_exports_the_same_matrix_without_overwriting(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        page = folder / "exercise.html"
        with (
            patch("socket.socket", side_effect=AssertionError("network")),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(main(["demo", "--html", str(page)]), 0)
            results = json.loads(out.getvalue())
            self.assertEqual(results["policies"]["always_stop"]["cases_passed"], 1)
            self.assertEqual(results["policies"]["always_send"]["pair_credit"], 0)
            self.assertEqual(results["policies"]["check_permission"]["pair_credit"], 1)
            text = page.read_text()
            match = re.search(r'id="examples">(.*?)</script>', text)
            assert match
            self.assertEqual(json.loads(match[1]), json.loads(json.dumps(demo.exercise(7)["examples"])))
            self.assertNotIn("{{", text)
            self.assertNotIn("https:", text)
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["demo", "--seed", "81", "--html", str(page)]), 2)
                self.assertEqual(main(["demo", "--seed", "-1"]), 2)
            self.assertEqual(page.read_text(), text)
