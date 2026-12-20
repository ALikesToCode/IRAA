import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import evidence, guide, plan, review_study
from iraa.cli import dispatch, parser
from iraa.transport import Output
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER


class GuideTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.original = plan.freeze(
            self.root / "workers", plan.Design((MODEL, OTHER), ("single", "repair"), seeds=(7,))
        )

    def test_roles_replay_without_inference_and_retain_missing_denominators(self):
        review = review_study.freeze(self.root / "reviews", (OTHER, MODEL), (7,))
        evidence.run_pending(self.original, infer, resolve, Mock())
        review_study.complete(review, infer, resolve, Mock())
        output = self.root / "guide.html"
        args = parser().parse_args(
            ["guide", str(self.original.root), "--reviews", str(review.root), "--html", str(output)]
        )
        with patch("iraa.ollama.infer") as backend, patch("iraa.ollama.resolve") as lookup:
            result = dispatch(args)
            self.assertEqual(result["settings"], 2)
            with self.assertRaises(FileExistsError):
                dispatch(args)
            backend.assert_not_called()
            lookup.assert_not_called()
        page = output.read_text()
        self.assertNotIn("https://", page)
        self.assertNotIn("innerHTML", page)
        data = json.loads(page.split('id="evidence">')[1].split("</script>")[0])
        self.assertEqual(len(data["workers"]), 20)
        self.assertEqual(len(data["reviews"]), 22)
        self.assertEqual(data["reviews"][0]["rows"][MODEL.label]["false_accept"], 28)
        self.assertEqual(data["workers"][0]["rows"][OTHER.label]["pairs"], 14)
        self.assertEqual(data["review_plan"], review.sha256)
        self.assertEqual(data["routes"]["status"], "diagnostic_only")
        self.assertEqual(len(data["routes"]["choices"]), 14)
        self.assertEqual(data["modes"][MODEL.label]["repair"]["assigned"], 28)
        self.assertNotIn("advice", json.dumps(data))
        self.assertNotIn("worker_report", page)

    def test_first_denominator_includes_budget_stops_before_a_report(self):
        study = plan.freeze(
            self.root / "budget",
            plan.Design((MODEL,), ("single", "repair"), seeds=(7,), workflows=("review",)),
        )

        def exceed_limit_on_defect(query, deadline):
            if query.stage != "write":
                return infer(query, deadline)
            facts = query.context["facts"]
            if int(facts["proposed"].split()[-1]) == int(facts["base"].split()[-1]) - 1:
                return Output('{"writes":[{"key":"verdict","value":"approve"}]}', 5, 12, "stop")
            return Output("{", 5, query.token_limit + 1, "length")

        evidence.run_pending(study, exceed_limit_on_defect, resolve, Mock())
        stats = guide.build([study.root])["modes"][MODEL.label]["repair"]
        self.assertEqual(stats["covered"], 2)
        self.assertEqual(stats["first"], [1, 2])
        self.assertEqual(stats["fixed"], [0, 0])
        self.assertEqual(stats["lost"], [0, 1])

    def test_no_rank_from_partial_or_single_setting(self):
        partial = guide.build([self.original.root])
        self.assertNotIn("reviews", partial)
        retry = partial["modes"][MODEL.label]["repair"]
        self.assertEqual((retry["covered"], retry["assigned"]), (0, 28))
        self.assertEqual(retry["first"], [0, 28])
        self.assertEqual(partial["workers"][0]["rows"][MODEL.label]["covered"], 0)
        self.assertEqual(partial["routes"]["status"], "withheld")
        self.assertEqual(partial["routes"]["rules"], {})
        one = plan.freeze(self.root / "other", plan.Design((MODEL,), ("single",), workflows=("hindi",)))
        data = guide.build([one.root])
        self.assertNotIn("modes", data)
        self.assertEqual(data["routes"]["status"], "withheld")

    def test_review_detail_splits_invalid_missing_and_repeated_inputs(self):
        workers = plan.freeze(self.root / "more", plan.Design((MODEL,), ("single",), seeds=(7, 29, 53)))
        review = review_study.freeze(self.root / "reviews", (MODEL,), (7, 29, 53))
        invalid = next(i for i, p in enumerate(review.items) if p.correct and p.condition == "history")
        review_study._record(review, invalid, lambda q, ms: Output("{", 3, 2, "stop"))
        sections = guide.build([workers.root], review.root)["reviews"]
        self.assertEqual([part["distinct"] for part in sections[:3]], [166, 82, 84])
        scores = sections[0]["rows"][MODEL.label]
        self.assertEqual(scores["invalid"], [1, 0])
        self.assertEqual(scores["missing"], [83, 84])
        self.assertEqual(scores["abstained"], [0, 0])
        self.assertEqual(sections[1]["rows"][MODEL.label]["invalid"], [0, 0])

    def test_cannot_attach_reviews_of_other_settings_or_seeds(self):
        for index, (actors, seeds) in enumerate(
            (((MODEL,), (7,)), ((MODEL, OTHER), (29,)), ((replace(MODEL, sha256="3" * 64), OTHER), (7,)))
        ):
            review = review_study.freeze(self.root / str(index), actors, seeds)
            with self.assertRaisesRegex(ValueError, "match|same seeds"):
                guide.build([self.original.root], review.root)

    def test_data_cannot_close_script_element(self):
        tag = "</script><script>throw 1</script>"
        page = guide.render({"label": tag}, compact=True)
        self.assertNotIn(tag, page)
        self.assertNotIn("<h1>", page)
        self.assertEqual(json.loads(page.split('id="evidence">')[1].split("</script>")[0]), {"label": tag})
