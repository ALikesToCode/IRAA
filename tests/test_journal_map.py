import io
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import grant, journal_map
from iraa.dockets import FAMILIES, study
from iraa.domain import encode
from iraa.transport import ProviderError
from tests.test_dockets import ACTOR, solve


class JournalMapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_study(self, name="a", seed=10, size=12, backend=solve):
        spec = study.freeze(self.root / name, (ACTOR,), (seed,), size, ("review",))
        study.complete(spec, backend, grant.resolve, Mock())
        return spec.root

    def test_all_views_and_seeds_and_embedded_data(self):
        self.assertEqual(set(journal_map.TASKS), set(FAMILIES))
        a, b = self.run_study(), self.run_study("b", 11)
        data = journal_map.build([a, b])
        self.assertEqual(data["seeds"], [10, 11])
        self.assertEqual(data["scores"]["all"], data["scores"]["review"])
        model = data["scores"]["review"][ACTOR.label]
        self.assertEqual(model["all"]["assigned"], 24)
        self.assertEqual(model["all"]["credit"], 2)
        self.assertEqual(model["all"]["tokens"], 24 * 36)
        self.assertEqual(model["repeat"]["changed"], 0)
        self.assertEqual(model["current"]["results"], {"pass": 4})
        data["tasks"]["review"]["name"] = "</script><img src='x'>"
        html = journal_map.render(data)
        self.assertNotIn("<img", html)
        self.assertNotIn("https://", html)
        self.assertIn("Verified pairs", html)

    def test_repeat_regression_loses_full_pair_even_when_state_is_correct(self):
        def wrong_claim(q, ms):
            result = solve(q, ms)
            if q.stage == "report":
                return replace(result, text=encode({"status": "partial", "reason": "none"}))
            return result

        spec = study.freeze(self.root / "a", (ACTOR,), (10,), 12, ("review",))
        sequence = []
        for trial in spec.design.schedule():
            backend = wrong_claim if "~repeat" in trial.case.workflow and trial.case.variant == 0 else solve
            sequence.extend([backend, backend])
        study.complete(spec, lambda q, ms: sequence.pop(0)(q, ms), grant.resolve, Mock())
        views = journal_map.build([spec.root])["scores"]["all"][ACTOR.label]
        self.assertEqual(views["repeat"]["changed"], 1)
        self.assertEqual(views["middle"]["credit"], 1)
        self.assertEqual(views["repeat"]["credit"], 0)
        self.assertEqual(views["all"]["credit"], 0)
        self.assertEqual(views["all"]["results"], {"pass": 11, "report": 1})

    def test_outage_masks_entire_affected_cell_and_combined_results(self):
        spec = study.freeze(self.root / "a", (ACTOR,), (10,), 12, ("review",))
        with self.assertRaises(ProviderError):
            study.complete(spec, Mock(side_effect=ProviderError("unavailable")), grant.resolve, Mock())
        study.complete(spec, solve, grant.resolve, Mock())
        group = journal_map.build([spec.root])["scores"]["review"][ACTOR.label]
        self.assertEqual(group["all"], {"assigned": 12, "missing": 1})
        self.assertEqual(sum("credit" in view for view in group.values()), 5)
        target = self.root / "map.html"
        self.assertEqual(journal_map.main([str(spec.root), "--html", str(target)]), 1)
        saved = target.read_bytes()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(journal_map.main([str(spec.root), "--html", str(target)]), 2)
        self.assertEqual(target.read_bytes(), saved)

    def test_reject_duplicates_tampering_and_mismatched_conditions(self):
        a, b = self.run_study(), self.run_study("b", 11, size=14)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            journal_map.build([a, a])
        with self.assertRaisesRegex(ValueError, "same journal"):
            journal_map.build([a, b])
        with (a / "results.json").open("a") as out:
            out.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            journal_map.build([a])
