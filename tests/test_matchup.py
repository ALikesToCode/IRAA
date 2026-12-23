import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.contrasts import MAIL, WORKSHOP
from iraa.domain import digest, encode
from iraa.mail_merge import packets, results
from iraa.matchup import main, matchup
from tests.test_calibration import workshop
from tests.test_contrasts import record


def two_settings(first, second, *, repeats=2):
    data = workshop(second, sorted({n for n, _ in second}), repeats=repeats)
    data["settings"]["first"] = workshop(first, sorted({n for n, _ in first}), repeats=repeats)["settings"][
        "other"
    ]
    return data


def compared(data):
    return matchup([data], "first", "other")["studies"][WORKSHOP]["comparison"]


class MatchupTests(unittest.TestCase):
    def test_third_setting_can_split_the_group_while_both_named_settings_miss(self):
        misses = [(1, "stop"), (1, "fee"), (2, "receipt")]
        data = two_settings(misses, misses)
        pair = compared(data)
        self.assertEqual(pair["split_draws"], 0)
        self.assertTrue(pair["both_recurring"])
        self.assertEqual((pair["both"], pair["neither"]), (5, 3))
        self.assertEqual(pair["first_minus_second"], 0)
        data["settings"].pop("correct")
        self.assertEqual(compared(data), pair)

    def test_distinct_misses_can_tie_and_do_not_imply_consequential_mistakes(self):
        data = two_settings([(1, "fee"), (2, "stop")], [(1, "stop"), (2, "receipt")])
        data["settings"]["other"]["trials"]["1"]["seed"]["2"]["lost_guaranteed"] = 0
        pair = compared(data)
        self.assertFalse(pair["both_recurring"])
        self.assertEqual(pair["split_draws"], 2)
        self.assertEqual(
            (pair["both"], pair["first_only"], pair["second_only"], pair["neither"]), (4, 2, 2, 0)
        )

    def test_removing_an_entire_draw_can_reverse_the_lead(self):
        data = two_settings([(2, "stop")], [(1, "fee"), (1, "receipt"), (1, "approval")])
        pair = compared(data)
        self.assertEqual(pair["first_minus_second"], 2)
        self.assertEqual([r["gap_without_draw"] for r in pair["draws"]], [-1, 3])
        self.assertFalse(pair["both_recurring"])

    def test_pair_partitions_and_gaps_against_direct_counts(self):
        keys = list(product((1, 2), ("fee", "stop")))
        misses = [{key for i, key in enumerate(keys) if n & (1 << i)} for n in range(16)]
        for a, b in product(misses, repeat=2):
            row = compared(two_settings(a, b))
            self.assertEqual(row["first_only"], len(b - a))
            self.assertEqual(row["second_only"], len(a - b))
            self.assertEqual(row["both"], 8 - len(a | b))
            self.assertEqual(row["neither"], len(a & b))
            self.assertEqual(row["first_minus_second"], len(b) - len(a))
            for r in row["draws"]:
                omit = r["draw"]
                gap = sum(n != omit for n, _ in b) - sum(n != omit for n, _ in a)
                self.assertEqual(r["gap_without_draw"], gap)

    def test_no_recurrence_decision_when_a_trial_is_missing(self):
        data = two_settings([(1, "fee"), (2, "stop")], [(1, "stop"), (2, "fee")], repeats=1)
        self.assertIsNone(compared(data)["both_recurring"])
        self.assertEqual(compared(data)["split_draws"], 2)

    def test_incomplete_work_is_not_a_zero(self):
        data = workshop([], [])
        data["settings"]["other"].update(matched=False, received=0, recorded=0)
        result = matchup([data], "other", "new")["studies"][WORKSHOP]
        self.assertEqual(result["first"], {"status": "missing"})
        self.assertEqual(result["second"], {"status": "unassigned"})
        self.assertIsNone(result["comparison"])
        self.assertEqual(result["source_sha256"], digest(data))
        front = matchup([data], "correct", "other")["studies"][WORKSHOP]
        self.assertIsNone(front["comparison"])
        self.assertEqual(front["first"]["passed"], 8)

    def test_loss_needs_a_failed_pair_on_its_own_draw(self):
        data = workshop([(1, "fee"), (1, "stop")], [1, 2])
        with self.assertRaisesRegex(ValueError, "same draw"):
            matchup([data], "correct", "other")

    def test_one_draw_cannot_leave_a_comparison_behind(self):
        data = two_settings([], [(1, "fee")])
        data["seeds"] = [1]
        for row in data["settings"].values():
            row.update(assigned=16, received=16, recorded=16)
            for trial in row["trials"].values():
                trial["seed"].pop("2")
                trial["pair_passes"] = {k: v for k, v in trial["pair_passes"].items() if k.startswith("1/")}
                trial["passed"] = sum(trial["pair_passes"].values())
        pair = compared(data)
        self.assertIsNone(pair["draws"][0]["gap_without_draw"])
        self.assertIsNone(pair["both_recurring"])

    def test_tool_use_is_taken_from_the_manifest_and_departures_are_excluded(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "study"
            labels = ("first", "other", "plain", "extra", "missing")
            seal = packets.prepare(path, (14201, 14202, 14203), labels, labels[:2])["manifest_sha256"]
            _, tasks = packets.verify(path, seal)
            for name in labels[:-1]:
                replies = [{"filters": t.opposite if name == "other" else t.constructed} for t in tasks]
                record(path, seal, name, replies, calculations=int(name != "plain"))
            source = results.report(path, seal)
        with self.assertRaisesRegex(ValueError, "same condition"):
            matchup([source], "first", "plain")
        row = matchup([source], "first", "extra")["studies"][MAIL]
        self.assertEqual(row["second"], {"status": "departure"})
        self.assertIsNone(row["comparison"])
        shift = two_settings([], [])
        result = matchup([source, shift], "first", "other")
        self.assertEqual(result, matchup([shift, source], "first", "other"))
        row = result["studies"][MAIL]
        self.assertEqual(row["first"]["condition"], "python")
        self.assertEqual(row["comparison"]["first_only"], 3)
        self.assertEqual(row["comparison"]["split_draws"], 3)

    def test_invalid_inputs_and_changed_report(self):
        data = workshop([], [])
        for docs, a, b in (([], "a", "b"), ([data, data], "a", "b"), ([data], "A", "a")):
            with self.assertRaises(ValueError):
                matchup(docs, a, b)
        altered = deepcopy(data)
        altered["settings"]["correct"]["trials"]["1"]["passed"] = 0
        with self.assertRaises(ValueError):
            matchup([altered], "correct", "other")
        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "study.json", Path(tmp) / "review.json"
            src.write_text(encode(data))
            args = [str(src), "--compare", "correct", "other"]
            out = io.StringIO()
            with redirect_stdout(out):
                main(args)
            dst.write_text(out.getvalue())
            verified = io.StringIO()
            with redirect_stdout(verified):
                main([*args, "--check", str(dst)])
            self.assertTrue(json.loads(verified.getvalue())["verified"])
            src.write_text(encode(workshop([(2, "fee")], [2])))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([*args, "--check", str(dst)])
            self.assertEqual(dst.read_text(), out.getvalue())
