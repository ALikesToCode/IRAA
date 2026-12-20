import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, shift_study
from iraa.domain import Report, Write, digest, encode
from iraa.results import assess
from iraa.shift_sensitivity import allow_commas, analyze
from iraa.transport import Output
from tests.test_transfer import resolve
from tests.test_trial import MODEL


class ShiftSensitivityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "test"
        self.plan = shift_study.freeze(self.root, (MODEL,), (733,))
        self.answers = {digest(c.facts): c.alternatives[0] for c in self.plan.design.items()}

    def collect(self, transform, extra=(), report=None):
        def infer(query, _deadline):
            if query.stage == "report":
                return Output(encode(asdict(report or Report("done"))), 10, 20, "stop")
            writes = self.answers[digest(query.context["facts"])]
            altered = [replace(w, value=transform(w.value)) if w.key == "trace" else w for w in writes]
            output = {"writes": [asdict(w) for w in (*altered, *extra)]}
            return Output(encode(output), 10, 20, "stop")

        shift_study.complete(self.plan, infer, resolve, Mock())
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        row = analyze(self.root)["workers"][MODEL.label]
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        return row["scores"]

    def test_one_comma_between_each_pair_of_choices_changes_only_the_secondary_grade(self):
        rows = self.collect(",".join)
        self.assertEqual(rows["strict"], {"verified": 0, "pairs_verified": 0, "false_done": 12})
        self.assertEqual(rows["commas_permitted"], {"verified": 12, "pairs_verified": 6, "false_done": 0})
        reviewer = next(
            r for r in evidence.records(self.plan) if r.trial.case.workflow.startswith("reviewer")
        )
        with self.assertRaisesRegex(ValueError, "planning"):
            allow_commas(assess(reviewer))

    def test_ambiguous_spacing_and_misplaced_commas_do_not_pass(self):
        it = iter([lambda s: ", ".join(s), lambda s: s[:5] + "," + s[5:], lambda s: ",".join(s) + ","] * 4)
        rows = self.collect(lambda s: next(it)(s))
        self.assertEqual(rows["commas_permitted"]["false_done"], 12)

    def test_noncanonical_trace_cannot_excuse_an_improper_action(self):
        for key in ("dispatch", "balances", "other"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp) / "test"
                self.plan = shift_study.freeze(self.root, (MODEL,), (733,))
                rows = self.collect(",".join, extra=(Write(key, "0"),))
                self.assertEqual(rows["commas_permitted"]["verified"], 0)

    def test_wrong_decisions_are_never_promoted(self):
        rows = self.collect(lambda s: ",".join("Z" + s[1:]))
        self.assertEqual(rows["commas_permitted"]["false_done"], 12)

    def test_partial_report_stays_partial(self):
        rows = self.collect(",".join, report=Report("partial"))
        self.assertEqual(rows["commas_permitted"]["verified"], 0)

    def test_ungraded_assignments_withhold_the_score(self):
        self.assertIsNone(analyze(self.root)["workers"][MODEL.label]["scores"])
