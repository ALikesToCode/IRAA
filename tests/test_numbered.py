import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.contrasts import WORKSHOP
from iraa.difficulty import render
from iraa.domain import digest, encode
from iraa.mail_merge import revisions
from iraa.numbered import chart, comparison, main, summary
from iraa.workshop.cases import EDITS
from tests.test_calibration import workshop
from tests.test_contrasts import record


def example():
    # The first draw in the manifest sorts last, and has several split pairs.
    report = workshop([(1, key) for key in EDITS[:3]], [1])
    report["settings"] = dict(zip(("opusmax", "astra"), report["settings"].values(), strict=True))
    report["seeds"] = [982731051, 100208761]
    mapping = dict(enumerate(report["seeds"], 1))
    for row in report["settings"].values():
        for trial in row["trials"].values():
            trial["seed"] = {str(mapping[int(k)]): v for k, v in trial["seed"].items()}
            trial["pair_passes"] = {
                f"{mapping[int(k[0])]}/{k[2:]}": v for k, v in trial["pair_passes"].items()
            }
    return report


class NumberedTests(unittest.TestCase):
    def test_no_generator_input_or_extra_fields_in_public_results(self):
        report = example()
        report["operator"] = "private-notes"
        original = deepcopy(report)
        result = summary([report])
        study = result["studies"][WORKSHOP]
        self.assertEqual(study["source_sha256"], digest(report))
        self.assertEqual(report, original)
        group = study["conditions"]["first"]
        self.assertEqual(group["counts"], {"all": 5, "split": 3, "none": 0, "split_draws": 1})
        self.assertFalse(group["distinguishes"])
        row = group["settings"]["astra"]
        self.assertEqual(row["loss_draws"], [1])
        self.assertFalse(row["recurring"])
        self.assertEqual(row["outcomes"], ["Miss"] * 3 + ["Pass"] * 5)
        self.assertEqual(study["pair_names"], [f"{i}/{j}" for i in (1, 2) for j in range(1, 5)])
        page = chart([report])
        self.assertIn("3 of 8 split", page)
        self.assertIn("1/1", page)
        self.assertIn("manifest order", page)
        self.assertIn("982731051", render([report]))
        for artifact in (encode(result), page, encode(comparison([report], "opusmax", "astra"))):
            for forbidden in ("982731051", "100208761", "private-notes", "seed"):
                self.assertNotIn(forbidden, artifact)

    def test_register_pairs_sorted_by_private_input_keep_their_own_delivery_errors(self):
        with TemporaryDirectory() as td:
            root = Path(td) / "amendments"
            labels = ("astra-py", "opusmax-py")
            seeds = (16003, 16001, 16002)
            seal = revisions.prepare(root, seeds, labels, labels)["manifest_sha256"]
            _, tasks = revisions.verify(root, seal)
            for label in labels:
                replies = [
                    {"filters": t.opposite if label == "astra-py" and t.seed == seeds[0] else t.constructed}
                    for t in tasks
                ]
                record(root, seal, label, replies, calculations=1)
            source = revisions.report(root, seal)
        result = summary([source])
        study = result["studies"][source["format"]]
        self.assertEqual(study["pair_names"], ["1/1", "2/1", "3/1"])
        row = study["conditions"]["python"]["settings"]["astra-py"]
        self.assertEqual(row["loss_draws"], [1])
        self.assertEqual(row["by_error"]["omitted"]["loss_draws"], [1])
        self.assertEqual(row["by_error"]["duplicates"]["loss_draws"], [])
        self.assertEqual(row["by_error"]["unauthorized"]["loss_draws"], [1])
        # The two sides of this pair miss in opposite directions.
        self.assertEqual(row["outcomes"], ["Omission · Extra", "Pass", "Pass"])
        self.assertNotIn("seed", encode(result))
        for seed in seeds:
            self.assertNotIn(f"{seed}/", chart([source]))

    def test_remove_a_whole_draw_by_manifest_position(self):
        record = comparison([example()], "opusmax", "astra")["studies"][WORKSHOP]
        self.assertEqual(record["second"]["loss_draws"], [1])
        rows = record["comparison"]["draws"]
        self.assertEqual([(r["draw"], r["gap_without_draw"]) for r in rows], [(1, 0), (2, 3)])
        self.assertEqual([r["first_only"] for r in rows], [3, 0])
        self.assertFalse(record["comparison"]["both_recurring"])

    def test_unanswered_and_unassigned_do_not_get_scores(self):
        report = example()
        report["settings"]["astra"].update(matched=False, received=17)
        result = comparison([report], "astra", "helium")["studies"][WORKSHOP]
        self.assertEqual(result["first"], {"status": "missing"})
        self.assertEqual(result["second"], {"status": "unassigned"})
        self.assertIsNone(result["comparison"])
        study = summary([report])["studies"][WORKSHOP]
        self.assertEqual(study["excluded"], {"astra": "missing"})
        self.assertIsNone(study["conditions"]["first"]["counts"])

    def test_reject_unpublished_setting_and_duplicate_study(self):
        report = example()
        with self.assertRaises(ValueError):
            summary([report, report])
        with self.assertRaises(ValueError):
            comparison([report], "astra", "internal-operator")
        report["settings"]["identity@example.test"] = report["settings"].pop("astra")
        for run in (summary, chart, lambda docs: comparison(docs, "opusmax", "astra")):
            with self.assertRaisesRegex(ValueError, "published setting"):
                run([report])

    def test_cli_verifies_source_binding_and_exclusive_output(self):
        with (
            TemporaryDirectory() as td,
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()),
        ):
            source = Path(td) / "source.json"
            target = Path(td) / "numbered.json"
            html = Path(td) / "chart.html"
            report = example()
            source.write_text(encode(report))
            main([str(source)])
            self.assertEqual(json.loads(stdout.getvalue()), summary([report]))
            target.write_text(stdout.getvalue())
            main([str(source), "--check", str(target)])
            main([str(source), "--html", str(html)])
            main([str(source), "--verify", str(html)])
            with self.assertRaises(SystemExit):
                main([str(source), "--html", str(html)])
            with self.assertRaises(SystemExit):
                main([str(source), "--compare", "opusmax", "astra", "--html", str(html)])
            source.write_text(encode({**report, "manifest_sha256": "b" * 64}))
            for flag, path in (("--check", target), ("--verify", html)):
                with self.assertRaises(SystemExit):
                    main([str(source), flag, str(path)])
