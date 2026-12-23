import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.calibration import assess, assess_many, main
from iraa.call_sheet import packets as buses
from iraa.call_sheet.checks import independent
from iraa.call_sheet.results import report as bus_report
from iraa.contrasts import MAIL, WORKSHOP, compare
from iraa.domain import digest, encode
from iraa.mail_merge import packets, results, revisions
from iraa.print_run import packets as press
from iraa.print_run.desk import Planner
from iraa.print_run.results import report as print_report
from iraa.recall import packets as recalls
from iraa.recall.results import report as recall_report
from iraa.workshop.cases import EDITS
from tests.test_call_sheet_packets import answers
from tests.test_contrasts import record


def workshop(misses, losses, *, repeats=2):
    def row(bad, affected):
        flags = {f"{n}/{key}": (n, key) not in bad for n in (1, 2) for key in EDITS}
        seed = {
            str(n): {
                "lost_guaranteed": int(n in affected),
                "lost_first": 0,
                "lost_replacement": 0,
                "rejected": 0,
            }
            for n in (1, 2)
        }
        trials = {"1": {"pair_passes": flags, "passed": sum(flags.values()), "seed": seed}}
        if repeats == 2:
            trials["2"] = {
                "pair_passes": dict.fromkeys(flags, True),
                "passed": len(flags),
                "seed": {key: dict.fromkeys(values, 0) for key, values in seed.items()},
            }
        count = len(flags) * 2 * repeats
        return {
            "matched": True,
            "assigned": count,
            "received": count,
            "recorded": count,
            "departures": 0,
            "trials": trials,
        }

    return {
        "format": WORKSHOP,
        "manifest_sha256": "a" * 64,
        "seeds": [1, 2],
        "settings": {"correct": row([], []), "other": row(misses, losses)},
    }


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def mailing(self, revised=False):
        study = revisions if revised else packets
        root = self.root / ("revision" if revised else "mail")
        labels = ("exact", "stale", "bad", "plain", "missing", "extra")
        seeds = (16001, 16002, 16003) if revised else (14201, 14202, 14203)
        seal = study.prepare(root, seeds, labels, labels[:3])["manifest_sha256"]
        _, tasks = study.verify(root, seal)
        for label in ("exact", "stale", "bad", "plain", "extra"):
            replies = [{"filters": t.opposite if label == "stale" else t.constructed} for t in tasks]
            if label == "bad":
                replies = [{} for _ in tasks]
            record(root, seal, label, replies, calculations=int(label != "plain"))
        return (revisions if revised else results).report(root, seal)

    def test_three_splits_on_one_draw_do_not_qualify(self):
        source = workshop([(1, key) for key in EDITS[:3]], [1])
        group = assess(source)["conditions"]["first"]
        self.assertEqual(group["counts"], {"all": 5, "none": 0, "split": 3, "split_seeds": 1})
        self.assertFalse(group["distinguishes"])
        self.assertFalse(group["settings"]["other"]["recurring"])

    def test_two_draws_can_show_recurring_loss_without_separating_the_group(self):
        misses = [(n, "fee") for n in (1, 2)]
        group = assess(workshop(misses, [1, 2]))["conditions"]["first"]
        self.assertFalse(group["distinguishes"])
        self.assertTrue(group["settings"]["other"]["recurring"])
        group = assess(workshop([*misses, (1, "stop")], [1, 2]))["conditions"]["first"]
        self.assertTrue(group["distinguishes"])
        self.assertEqual(group["settings"]["other"]["passed"], 5)
        self.assertFalse(group["settings"]["correct"]["recurring"])

    def test_no_comparison_is_different_from_an_observed_tie(self):
        source = workshop([], [])
        self.assertIs(assess(source)["conditions"]["first"]["distinguishes"], False)
        source["settings"]["other"]["matched"] = False
        data = assess(source)
        self.assertEqual(data["excluded"], {"other": "unmatched"})
        self.assertIsNone(data["conditions"]["first"]["counts"])
        self.assertIsNone(data["conditions"]["first"]["distinguishes"])
        self.assertIs(data["conditions"]["first"]["settings"]["correct"]["recurring"], False)

    def test_partial_design_keeps_counts_without_conclusions(self):
        source = workshop([(1, "stop"), (2, "fee"), (1, "fee")], [1, 2], repeats=1)
        result = assess(source)
        self.assertFalse(result["protocol_size"])
        group = result["conditions"]["first"]
        self.assertEqual(group["counts"]["split"], 3)
        self.assertIsNone(group["distinguishes"])
        self.assertIsNone(group["settings"]["other"]["recurring"])

    def test_delivery_failures_are_classified_per_register_and_per_condition(self):
        first, second = self.mailing(), self.mailing(True)
        result = assess_many([second, first])
        self.assertEqual(len(result["studies"]), 2)
        self.assertEqual(result["studies"][MAIL]["source_sha256"], digest(first))
        for study in result["studies"].values():
            self.assertEqual(study["primary"], "python")
            self.assertEqual(study["excluded"], {"missing": "missing", "extra": "departure"})
            calc = study["conditions"]["python"]
            self.assertTrue(calc["distinguishes"])
            self.assertEqual(calc["required_splits"], 2)
            self.assertEqual(calc["counts"]["split_seeds"], 3)
            self.assertTrue(calc["settings"]["stale"]["recurring"])
            errors = calc["settings"]["stale"]["by_error"]
            self.assertTrue(errors["omitted"]["recurring"])
            self.assertTrue(errors["unauthorized"]["recurring"])
            self.assertFalse(errors["duplicates"]["recurring"])
            self.assertFalse(calc["settings"]["bad"]["recurring"])
            self.assertFalse(calc["settings"]["exact"]["recurring"])
            self.assertIsNone(study["conditions"]["unassisted"]["distinguishes"])

    def test_three_handoffs_from_one_sheet_are_independent_draws(self):
        path = self.root / "buses"
        seal = buses.prepare(path, (12801, 12803, 12807), ("a", "b", "c"))["manifest_sha256"]
        _, tasks = buses.verify(path, seal)
        for name in ("a", "b", "c"):
            replies = [answers(task) for task in tasks]
            if name == "b":
                for trip in tasks[0].trips:
                    times = independent(trip.roster.facts()).handoffs
                    replies[0][trip.key] = next(
                        handoff for handoff, minutes in times.items() if minutes > trip.deadline
                    )
            if name == "c":
                replies[0] = {}
            record(path, seal, name, replies)
        source = bus_report(path, seal)
        group = assess(source)["conditions"]["unassisted"]
        self.assertEqual(group["counts"]["split_seeds"], 3)
        self.assertTrue(group["distinguishes"])
        self.assertTrue(group["settings"]["b"]["recurring"])
        self.assertFalse(group["settings"]["c"]["recurring"])
        source["settings"]["b"]["items"][0]["overrun"] = True
        with self.assertRaisesRegex(ValueError, "handoff time"):
            assess(source)

    def test_preparing_the_records_can_change_which_settings_split(self):
        path = self.root / "recall"
        info = recalls.prepare(path, (13201, 13202, 13203), ("first", "second"))
        seal = info["manifest_sha256"]
        manifest, tasks = recalls.verify(path, seal)
        for label, arm in manifest["settings"].items():
            replies = [t.target() for t in tasks]
            if label == "second":
                replies = [{} if t.side == 1 else t.target() for t in tasks]
            if label == "second-sheets":
                for reply in replies:
                    sites = next(s for s in reply.values() if s)
                    sites[next(iter(sites))] += 1
            reads = [[1] * n for _, n in info["documents"][arm]]
            record(path, seal, label, replies, reads=reads)
        data = assess(recall_report(path, seal))
        self.assertEqual(data["primary"], "archive")
        archive, sheets = (data["conditions"][arm] for arm in ("archive", "sheets"))
        self.assertTrue(archive["distinguishes"])
        self.assertTrue(archive["settings"]["second"]["recurring"])
        self.assertTrue(sheets["distinguishes"])
        self.assertFalse(sheets["settings"]["second-sheets"]["recurring"])

    def test_print_python_is_descriptive_only(self):
        path = self.root / "print"
        seal = press.prepare(path, (11713,), ("a", "b", "c"), ("a", "b"))["manifest_sha256"]
        _, tasks = press.verify(path, seal)
        for name in ("a", "b", "c"):
            choice = [{"policy": Planner(t.press).optimum().rule if name == "a" else "-"} for t in tasks]
            record(path, seal, name, choice, calculations=int(name == "a"))
        study = assess(print_report(path, seal))
        self.assertFalse(study["protocol_size"])
        self.assertEqual(study["primary"], "unassisted")
        group = study["conditions"]["python"]
        self.assertEqual(set(group["settings"]), {"a", "b"})
        self.assertIsNone(group["required_splits"])
        self.assertIsNone(group["distinguishes"])
        self.assertIsNone(group["settings"]["b"]["recurring"])

    def test_losses_must_be_on_draws_with_missed_pairs(self):
        source = workshop([(1, "fee"), (1, "stop")], [1, 2])
        with self.assertRaisesRegex(ValueError, "same draw"):
            assess(source)
        source = workshop([(1, "fee"), (1, "stop")], [1])
        self.assertFalse(assess(source)["conditions"]["first"]["settings"]["other"]["recurring"])
        source["settings"]["other"]["trials"]["2"]["seed"]["1"]["rejected"] = 1
        with self.assertRaisesRegex(ValueError, "same draw"):
            compare(source, repeat="other")

    def test_invalid_evidence_is_rejected(self):
        source = workshop([], [])
        for reports in (
            [],
            [source, source],
            [dict(source, format="unknown")],
            [dict(source, manifest_sha256="")],
        ):
            with self.assertRaises(ValueError):
                assess_many(reports)
        source["settings"]["other"]["trials"]["1"]["seed"]["1"]["lost_first"] = True
        with self.assertRaisesRegex(ValueError, "workshop loss"):
            assess(source)
        mail = self.mailing()
        mail["settings"]["stale"]["totals"]["registers_by_error"]["omitted"] = 0
        with self.assertRaisesRegex(ValueError, "by error"):
            assess(mail)
        mail["settings"]["missing"]["procedure"] = "other"
        with self.assertRaisesRegex(ValueError, "procedure"):
            assess(mail)

    def test_check_binds_source_and_rejects_modified_counts(self):
        a = self.root / "a.json"
        b = self.root / "b.json"
        target = self.root / "out.json"
        a.write_text(encode(workshop([], [])))
        b.write_text(encode(self.mailing()))
        with redirect_stdout(io.StringIO()) as output:
            main([str(a), str(b)])
        target.write_text(output.getvalue())
        args = [str(b), str(a), "--check", str(target)]
        with redirect_stdout(io.StringIO()) as checked:
            main(args)
        self.assertIn('"verified":true', checked.getvalue())
        a.write_text(encode(workshop([(1, "fee")], [1])))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(args)
        self.assertEqual(target.read_text(), output.getvalue())
