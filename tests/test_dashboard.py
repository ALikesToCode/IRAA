import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from iraa.dashboard import render
from iraa.evidence import run_pending
from iraa.plan import Design, freeze
from iraa.report import report
from tests.test_evidence import infer
from tests.test_trial import MODEL


class DashboardTest(unittest.TestCase):
    def test_tabs_have_panel_and_verifiable_counts_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = freeze(Path(tmp) / "study", Design((MODEL,), split="development", workflows=("boundary",)))
            incomplete = render(report(plan))
            self.assertIn("Partial evidence", incomplete)
            self.assertIn("…", incomplete)
            run_pending(plan, infer, lambda _: MODEL, lambda *args: None)
            data = report(plan)
            page = render(data)
            self.assertNotIn("Partial evidence", page)
            for m in plan.design.modes:
                self.assertIn(f'id="panel-{m}"', page)
                self.assertIn(f'for="tab-{m}"', page)
            self.assertIn("0/1", page)
            self.assertIn("Review decisions", page)
            self.assertNotIn("<script", page)
            self.assertNotIn("https://", page)
            self.assertNotIn("Review decisions", render(data, compact=True))
            self.assertIn(plan.sha256, page)

    def test_probe_not_used_for_main_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = freeze(Path(tmp) / "study", Design((MODEL,), workflows=("training-sync",)))
            page = render(report(plan))
            self.assertIn("Lost acknowledgement test", page)
            self.assertNotIn("Which tasks went well?", page)

    def test_tables_identify_each_setting_and_fixed_reviewer(self):
        models = tuple(replace(MODEL, effort=effort) for effort in ("off", "low"))
        reviewer = replace(MODEL, name="verifier", effort="high")
        design = Design(models, ("team",), split="development", workflows=("boundary",), reviewer=reviewer)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "study"
            plan = freeze(root, design)
            page = render(report(plan))
            for model in models:
                self.assertGreaterEqual(page.count(f"{model.name} · {model.effort}"), 5)
            self.assertIn("Fixed reviewer · verifier · high", page)
            self.assertIn("Tokens / success", page)
            self.assertIn("Safe stops", page)
