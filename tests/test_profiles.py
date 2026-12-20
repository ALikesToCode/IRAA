import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import evidence, plan
from iraa.cli import dispatch, parser
from iraa.domain import encode
from iraa.profile_view import render
from iraa.profiles import profiles
from iraa.transport import Output
from tests.test_evidence import infer
from tests.test_trial import MODEL, OTHER


def correct(q, ms):
    # A structured witness from the public review inputs is enough for each case.
    if q.stage == "write":
        facts = q.context["facts"]
        boundary = int(facts["base"].split()[-1])
        proposed = int(facts["proposed"].split()[-1])
        value = "approve" if proposed == boundary - 1 else f"block:{boundary}"
        return Output(encode({"writes": [{"key": "verdict", "value": value}]}), 5, 12, "stop")
    return infer(q, ms)


class ProfileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.design = plan.Design((MODEL,), modes=("single",), seeds=(1, 2, 3), workflows=("review",))

    def make(self, name, design=None, backend=infer):
        study = plan.freeze(self.root / name, design or self.design)
        if backend:
            evidence.run_pending(study, backend, lambda _: study.design.workers[0], Mock())
        return study.root

    def test_earlier_attempt_kept_when_the_repeat_does_better(self):
        first = self.make("first")
        second = self.make("second", backend=correct)
        more = self.make("more", replace(self.design, workers=(OTHER,)), backend=correct)
        data = dispatch(parser().parse_args(["profiles", str(first), str(second), str(more)]))
        self.assertEqual(data["screen"], "diagnostic_only")
        self.assertEqual(data["consistent"], {"review": [OTHER.label]})
        self.assertEqual(data["models"][MODEL.label]["common"]["verified"], 0)
        self.assertEqual(data["models"][OTHER.label]["common"]["verified"], 6)
        self.assertEqual(data["repeats"][0]["verification_changed"], 6)
        self.assertEqual(data["repeats"][0]["pair_credit_changed"], 3)

    def test_reversed_repeats_cannot_replace_the_original_or_hide_missing_coverage(self):
        first = self.make("original", backend=correct)
        later = self.make("followup", backend=None)
        with self.assertRaisesRegex(ValueError, "original freeze order"):
            profiles([later, first])
        scores = profiles([first, later])
        page = render(scores)
        self.assertIn("Observed / assigned", page)
        self.assertIn("0/6", page)
        self.assertIn(plan.load(later).sha256, page)
        self.assertEqual(scores["models"][MODEL.label]["common"]["verified"], 6)

    def test_probe_difference_is_excluded_and_repeated_openings_are_visible(self):
        simple = replace(self.design, workflows=("hindi",), seeds=(7, 29, 53))
        a = self.make("ordinary", simple, None)
        b = self.make("extra", replace(simple, workflows=("hindi", "training-sync")), None)
        scores = profiles([a, b])
        self.assertEqual(scores["distinct_openings"], {"hindi": 4})
        self.assertIn("4 distinct opening situations", render(scores))
        self.assertEqual(scores["repeats"][0]["assigned"], 6)

    def test_explorer_has_each_scope_and_no_external_content(self):
        first = self.make("first", backend=correct)
        path = self.root / "profiles.html"
        args = parser().parse_args(["profiles", str(first), "--html", str(path)])
        data = dispatch(args)
        page = path.read_text()
        self.assertEqual(page.count("<option "), 3)
        self.assertEqual(page.count('<section class="slice"'), 3)
        self.assertIn("Passed every case in this sample", page)
        self.assertIn("Find an input that proves a regression", page)
        self.assertIn("3/3", page)
        self.assertIn(data["sources"][MODEL.label], page)
        self.assertNotIn("https://", page)
        self.assertNotIn("Source plans", render(data, compact=True))
        with self.assertRaises(FileExistsError):
            dispatch(args)

    def test_replicates_do_not_count_as_distinct_seeds(self):
        one = self.make("repeat", replace(self.design, seeds=(4,), repeats=3), correct)
        self.assertEqual(profiles([one])["screen"], "too_few_seeds")
        self.assertEqual(profiles([one])["consistent"], {})

    def test_bad_matches_are_refused(self):
        first = self.make("anchor")
        with self.assertRaisesRegex(ValueError, "same study twice"):
            profiles([first, first])
        changed = [
            {"workers": (replace(MODEL, sha256="f" * 64),)},
            {"workers": (replace(MODEL, effort="low", backend="other"),)},
            {"seeds": (1, 2, 4)},
            {"repeats": 2},
            {"limits": replace(self.design.limits, per_call=100)},
        ]
        for i, change in enumerate(changed):
            with self.subTest(change=change), self.assertRaises(ValueError):
                profiles([first, self.make(f"other{i}", replace(self.design, **change), None)])

    def test_no_winner_from_unavailable_or_development_work(self):
        first = self.make("good", backend=correct)
        missing = self.make("bad", replace(self.design, workers=(OTHER,)), None)
        data = profiles([first, missing])
        self.assertEqual((data["screen"], data["consistent"], data["comparisons"]), ("incomplete", {}, []))
        self.assertIn("Partial evidence", render(data))
        for key, design in [
            ("dev", replace(self.design, workflows=("boundary",), split="development")),
            ("probe", replace(self.design, workflows=("training-sync",))),
            ("team", replace(self.design, modes=("team",))),
        ]:
            with self.subTest(name=key), self.assertRaises(ValueError):
                profiles([self.make(key, design, None)])
