import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.call_sheet import packets as buses
from iraa.call_sheet.results import report as bus_report
from iraa.contrasts import compare, main
from iraa.domain import digest, encode
from iraa.print_run import packets as press
from iraa.print_run.desk import Planner
from iraa.print_run.results import report as print_report
from iraa.recall import packets as recalls
from iraa.recall.results import report as recall_report
from iraa.stockroom import packets as stock
from iraa.stockroom.results import report as stock_report
from iraa.workshop import study
from iraa.workshop.report import report as workshop_report
from tests.test_call_sheet_packets import answers
from tests.test_stockroom_packets import SEEDS, write_answers
from tests.test_workshop_study import operate


def record(root, seal, setting, replies, *, calculations=None, reads=None):
    hashes = []
    for n, reply in enumerate(replies, 1):
        raw = encode(reply).encode()
        (root / setting / f"answer-{n}.json").write_bytes(raw)
        hashes.append(sha256(raw).hexdigest())
    data = {
        "setting": setting,
        "manifest_sha256": seal,
        "identity_confirmed": True,
        "response_sha256": hashes,
        "reads": [1] * len(hashes) if reads is None else reads,
        "outputs": [50] * len(hashes),
        "elapsed_ms": [100] * len(hashes),
        "other_tools": [0] * len(hashes),
    }
    if calculations is not None:
        data["calculations"] = [calculations] * len(hashes)
    (root / setting / "measurement.json").write_text(encode(data))


class ContrastTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "study"

    def buses(self):
        seal = buses.prepare(self.root, (12801,), ("a", "b", "missing"))["manifest_sha256"]
        _, tasks = buses.verify(self.root, seal)
        for label, size in [("a", "district"), ("b", "town")]:
            replies = [answers(s) for s in tasks]
            target = next(t for t in tasks[0].trips if t.size == size)
            replies[0][target.key] = "BFF" if label == "a" else None
            record(self.root, seal, label, replies)
        return bus_report(self.root, seal)

    def recalls(self):
        info = recalls.prepare(self.root, (13201,), ("a", "b", "waiting"))
        seal = info["manifest_sha256"]
        manifest, tasks = recalls.verify(self.root, seal)
        for label in ("a", "b", "a-sheets", "b-sheets"):
            docs = info["documents"][manifest["settings"][label]]
            replies = [t.target() for t in tasks]
            if label == "b-sheets":
                site = next(s for s in replies[0].values() if s)
                site[next(iter(site))] += 1
            submitted = [{}, None, *replies[2:]] if label == "a" else replies
            record(self.root, seal, label, submitted, reads=[[1] * n for _, n in docs])
        return recall_report(self.root, seal)

    def test_prepared_sheets_never_compete_with_archives_by_default(self):
        source = self.recalls()
        data = compare(source, ("a", "a-sheets"))
        self.assertEqual(data["primary"]["settings"], ["a", "b"])
        self.assertEqual(data["sheets"]["settings"], ["a-sheets", "b-sheets"])
        self.assertEqual(data["primary"]["split_seeds"], [13201])
        self.assertEqual(len(data["sheets"]["split"]), 1)
        self.assertEqual(data["excluded"], {"waiting": "missing", "waiting-sheets": "missing"})
        self.assertEqual(data["settings"]["a"]["loss_seeds"], [13201])
        self.assertEqual(data["settings"]["b-sheets"]["loss_seeds"], [])
        self.assertEqual(len(data["comparison"]["gained"]), 2)
        self.assertEqual(data["comparison"]["lost"], [])
        self.assertEqual(len(compare(source, ("b", "b-sheets"))["comparison"]["lost"]), 1)

    def test_recall_refuses_mixed_views_or_inconsistent_evidence(self):
        source = self.recalls()
        row = source["settings"]["a"]
        for target, field, bad in [
            (row, "arm", "sheets"),
            (row["items"][0], "missing_sites", True),
            (row["items"][0], "required_lines", 0),
            (row["items"][1], "traced", True),
            (row["items"][2], "short", 1),
            (row["totals"], "cases", 3),
            (row["totals"], "seeds_with_loss", 0),
            (source, "pair_order", source["pair_order"][:1]),
        ]:
            original = target[field]
            target[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare(source)
            target[field] = original

    def test_stockroom_wrong_approvals_and_repaired_pairs(self):
        seal = stock.prepare(self.root, SEEDS, ("exact", "approve", "extra"))["manifest_sha256"]
        _, tasks = stock.verify(self.root, seal)
        write_answers(self.root, tasks, seal, "approve", approve=True)
        write_answers(self.root, tasks, seal, "exact")
        write_answers(self.root, tasks, seal, "extra", extras=1)
        source = stock_report(self.root, seal)
        data = compare(source, ("approve", "exact"))
        self.assertEqual(data["settings"]["approve"]["loss_seeds"], list(SEEDS))
        self.assertEqual(data["settings"]["exact"]["loss_seeds"], [])
        self.assertEqual(data["excluded"], {"extra": "departure"})
        self.assertEqual(len(data["comparison"]["gained"]), 4)
        self.assertEqual(data["primary"]["split_seeds"], list(SEEDS))
        source["settings"]["approve"]["items"][0]["witness"] = 0
        with self.assertRaisesRegex(ValueError, "boolean"):
            compare(source)

    def test_equal_scores_hide_different_misses(self):
        source = self.buses()
        data = compare(source, ("a", "b"))
        self.assertEqual(data["source_sha256"], digest(source))
        self.assertEqual(data["excluded"], {"missing": "missing"})
        self.assertEqual(data["primary"]["split_seeds"], [12801])
        self.assertEqual(data["primary"]["all"], ["12801/depot"])
        self.assertEqual(data["primary"]["none"], [])
        self.assertEqual(data["comparison"]["gained"], ["12801/district"])
        self.assertEqual(data["comparison"]["lost"], ["12801/town"])
        self.assertEqual(data["settings"]["a"]["loss_seeds"], [12801])
        self.assertEqual(data["settings"]["b"]["loss_seeds"], [])
        for bad in (("a", "missing"), ("a", "a"), ("a", "other")):
            with self.assertRaises(ValueError):
                compare(source, bad)
        with self.assertRaises(ValueError):
            compare(source, repeat="a")

    def test_incomplete_records_cannot_be_marked_matched(self):
        source = self.buses()
        source["settings"]["a"]["received"] = 1
        with self.assertRaisesRegex(ValueError, "incomplete"):
            compare(source)
        source["settings"]["a"]["received"] = 2
        source["controls"][0] = source["controls"][1]
        with self.assertRaisesRegex(ValueError, "duplicate side"):
            compare(source)

    def test_public_items_must_support_the_pair_passes(self):
        source = self.buses()
        totals = source["settings"]["a"]["totals"]
        flags = totals["pair_passes"]
        i = flags.index(False)
        flags[i] = 0
        with self.assertRaisesRegex(ValueError, "boolean"):
            compare(source)
        flags[i] = True
        with self.assertRaisesRegex(ValueError, "total"):
            compare(source)
        totals["pairs_verified"] += 1
        with self.assertRaisesRegex(ValueError, "items"):
            compare(source)
        source["pairs"].append(source["pairs"][0])
        with self.assertRaisesRegex(ValueError, "pair list"):
            compare(source)

    def test_allowing_calculations_is_a_separate_condition(self):
        labels = ("plain", "calc", "extra", "wait")
        seal = press.prepare(self.root, (11713,), labels, ("calc",))["manifest_sha256"]
        _, tasks = press.verify(self.root, seal)
        perfect = [{"policy": Planner(t.press).optimum().rule} for t in tasks]
        record(self.root, seal, "plain", [{"policy": "-"}, None, *perfect[2:]], calculations=0)
        record(self.root, seal, "calc", perfect, calculations=1)
        record(self.root, seal, "extra", perfect, calculations=1)
        source = print_report(self.root, seal)
        data = compare(source, ("plain", "calc"))
        self.assertIsNone(data["primary"])
        self.assertEqual(data["excluded"], {"wait": "missing", "extra": "departure"})
        self.assertTrue(data["settings"]["calc"]["assisted"])
        self.assertEqual(data["settings"]["plain"]["loss_seeds"], [11713])
        self.assertEqual(len(data["comparison"]["gained"]), 2)
        self.assertEqual(data["comparison"]["lost"], [])
        with self.assertRaises(ValueError):
            compare(source, ("calc", "extra"))

    def test_repeat_retains_both_directions_and_ignores_unrecorded_runs(self):
        seal = study.prepare(self.root, (10453,), ("x", "y"), 2)["manifest_sha256"]
        _, jobs = study.verify(self.root, seal)
        for job in jobs:
            retry = job.change == ("receipt" if job.trial == 1 else "fee")
            operate(self.root / job.key, job, retry=retry)
            if job.setting == "x":
                study.measurement(
                    self.root,
                    seal,
                    job.key,
                    completed=True,
                    identity_confirmed=True,
                    other_tools=0,
                    elapsed_ms=7,
                    output_tokens=120,
                )
        source = workshop_report(self.root, seal)
        data = compare(source, repeat="x")
        self.assertEqual(data["excluded"], {"y": "unmatched"})
        self.assertEqual(data["settings"]["x"]["loss_seeds"], [10453])
        self.assertEqual(data["repeat"]["gained"], ["10453/receipt"])
        self.assertEqual(data["repeat"]["lost"], ["10453/fee"])
        self.assertEqual(len(data["repeat"]["both"]), 2)
        self.assertIsNone(data["primary"])
        with self.assertRaises(ValueError):
            compare(source, repeat="y")

    def test_saved_contrast_is_bound_to_the_original_report(self):
        data = self.buses()
        src = self.root / "report.json"
        src.write_text(encode(data))
        saved = self.root / "comparison.json"
        args = [str(src), "--compare", "a", "b"]
        with redirect_stdout(io.StringIO()) as first:
            main(args)
        saved.write_text(first.getvalue())
        with redirect_stdout(io.StringIO()) as checked:
            main([*args, "--check", str(saved)])
        self.assertIn('"verified":true', checked.getvalue())
        data["manifest_sha256"] = "0" * 64
        src.write_text(encode(data))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([*args, "--check", str(saved)])


if __name__ == "__main__":
    unittest.main()
