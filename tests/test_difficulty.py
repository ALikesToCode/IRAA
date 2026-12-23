import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.call_sheet import packets as buses
from iraa.call_sheet.checks import independent
from iraa.call_sheet.results import report as bus_report
from iraa.difficulty import main, render
from iraa.domain import digest, encode
from iraa.reserve.cases import assignments, first_available, teachers
from iraa.reserve.packets import prepare
from iraa.reserve.results import report
from iraa.reserve.solver import solve
from tests.test_calibration import workshop
from tests.test_call_sheet_packets import answers
from tests.test_contrasts import record
from tests.test_reserve_study import SEEDS


class DifficultyPageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_bars_and_loss_draws_answer_different_questions(self):
        data = workshop([(1, "stop"), (2, "fee")], [1, 2])
        page = render([data])
        self.assertIn("6 all pass, 2 split, 0 all miss", page)
        self.assertIn("Below criterion", page)
        self.assertIn("1, 2 <strong>Recurring</strong>", page)
        self.assertEqual(page.count('class="miss"'), 2)
        self.assertIn(digest(data), page)
        self.assertNotIn("<script", page)
        del data["settings"]["correct"]
        page = render([data])
        self.assertIn("Need two settings", page)
        self.assertNotIn("Below criterion", page)
        self.assertIn("<strong>Recurring</strong>", page)
        self.assertIn("Outside the planned sample size", render([workshop([], [], repeats=1)]))

    def test_splits_respect_conditions_and_incomplete_settings(self):
        root = self.root / "reserve"
        labels = ("a", "b", "c", "d", "e")
        seal = prepare(root, SEEDS, labels, ("c",))["manifest_sha256"]
        best, bad = [], []
        for t in assignments(SEEDS):
            table = solve(t.day)
            best.append(json.loads(table.policy(t.hold).sample(t.day).raw()))
            roster = teachers(t.day, table.hindsight.cheapest[0])
            bad.append(json.loads(first_available(t.day, roster, specialist=False).raw()))
        for label, replies, n in (("a", best, 0), ("b", bad, 0), ("c", best, 1), ("d", best, 1)):
            record(root, seal, label, replies, calculations=n)
        source = report(root, seal)
        page = render([source])
        self.assertEqual(page.count("Unsafe roster"), 4)
        self.assertIn("4 of 4 split · Criterion met", page)
        self.assertIn("1 matched setting · Need two settings", page)
        self.assertIn("d (departure), e (missing)", page)
        self.assertNotIn(bad[0]["first"], page)
        self.assertNotIn(bad[0]["roster"], page)
        self.assertNotIn("answer-", page)
        source["settings"]["a"]["items"][0]["verified"] = False
        with self.assertRaises(ValueError):
            render([source])

    def test_late_handoff_and_bad_format_stay_distinct(self):
        root = self.root / "buses"
        seal = buses.prepare(root, (12801, 12803, 12807), ("a", "b", "c"))["manifest_sha256"]
        _, tasks = buses.verify(root, seal)
        good = [answers(task) for task in tasks]
        trip = tasks[0].trips[0]
        late = next(
            code
            for code, minutes in independent(trip.roster.facts()).handoffs.items()
            if minutes > trip.deadline
        )
        record(root, seal, "a", good)
        record(root, seal, "b", [{**good[0], trip.key: late}, *good[1:]])
        record(root, seal, "c", [{}, *good[1:]])
        source = bus_report(root, seal)
        data = [source, workshop([], [])]
        page = render(data)
        self.assertEqual(page, render(reversed(data)))
        self.assertEqual(page.count("Over time"), 1)
        self.assertEqual(page.count("Invalid handoff"), 3)

    def test_cli_binds_inputs_and_does_not_overwrite(self):
        source = self.root / "results.json"
        target = self.root / "page.html"
        data = workshop([], [])
        source.write_text(encode(data))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            main([str(source), "--html", str(target)])
            main([str(source), "--verify", str(target)])
            with self.assertRaises(SystemExit):
                main([str(source), "--html", str(target)])
            source.write_text(encode({**data, "manifest_sha256": "b" * 64}))
            with self.assertRaises(SystemExit):
                main([str(source), "--verify", str(target)])
        self.assertEqual(target.read_text(), render([data]))
        data["settings"]["<example>"] = data["settings"].pop("other")
        with self.assertRaisesRegex(ValueError, "public setting"):
            render([data])
