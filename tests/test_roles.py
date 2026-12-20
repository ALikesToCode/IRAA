import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import evidence, plan, review_study, roles
from iraa.cli import dispatch, parser
from tests.test_evidence import infer
from tests.test_trial import MODEL, OTHER


class RoleTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cloud = replace(OTHER, backend="openai/responses")
        self.primary = self.make("local", MODEL)
        self.secondary = self.make("remote", self.cloud)

    def make(self, key, actor, seeds=(7,), repeats=1):
        folder = self.root / key
        study = plan.freeze(folder / "work", plan.Design((actor,), ("single",), seeds, repeats))
        review = review_study.freeze(folder / "review", (actor,), seeds)
        return [review.root, study.root]

    def test_pairs_keep_separate_denominators_and_missing_response_counts(self):
        review_study.complete(review_study.load(self.primary[0]), infer, Mock(return_value=MODEL), Mock())
        evidence.run_pending(plan.load(self.primary[1]), infer, Mock(return_value=MODEL), Mock())
        data = roles.build([self.primary, self.secondary])
        self.assertEqual(data["distinct"]["all"], [28, 56])
        self.assertEqual(len(data["groups"]), 2)
        first, second = data["groups"]
        self.assertEqual(len(first["sections"]), 20)
        self.assertEqual(second["backend"], "openai/responses")
        self.assertEqual(len(first["sections"][0]["rows"]), 1)
        one = first["sections"][0]["rows"][0]
        self.assertEqual(one["work"]["pairs"], 14)
        self.assertEqual(one["work"]["tokens"], 56 * 115)
        self.assertEqual(one["review"]["pairs"], 28)
        self.assertEqual(one["review"]["false_accept"], 28)
        self.assertEqual(one["review"]["credit"], 0)
        self.assertEqual(one["review"]["tokens"], 56 * 115)
        other = second["sections"][0]["rows"][0]
        self.assertEqual(other["work"]["covered"], 0)
        self.assertEqual(other["review"]["no_verdict"], [28, 28])
        self.assertIsNone(other["review"]["seconds"])
        for section in first["sections"]:
            self.assertEqual(section["rows"][0]["work"]["pairs"] * 2, section["rows"][0]["review"]["pairs"])

    def test_mismatched_actors_seeds_and_repeats_refused(self):
        with self.assertRaisesRegex(ValueError, "identities"):
            roles.build([[self.primary[0], self.secondary[1]]])
        custom = self.make("later", self.cloud, (29,))
        with self.assertRaisesRegex(ValueError, "samples differ"):
            roles.build([[self.secondary[0], custom[1]]])
        with self.assertRaisesRegex(ValueError, "different tasks"):
            roles.build([self.primary, custom])
        with self.assertRaisesRegex(ValueError, "one observation"):
            roles.build([self.make("several", MODEL, repeats=2)])
        with self.assertRaises(ValueError):
            roles.build([[self.primary[0]]])
        with self.assertRaisesRegex(ValueError, "only one group"):
            roles.build([self.primary, self.make("other", MODEL)])

    def test_same_backend_and_respondent_set_within_group(self):
        mixed = review_study.freeze(self.root / "mixed", (MODEL, self.cloud), (7,))
        with self.assertRaisesRegex(ValueError, "separate inference backends"):
            roles.build([[mixed.root, self.primary[1], self.secondary[1]]])

    def test_offline_output_contains_only_summary_data(self):
        dest = self.root / "summary.html"
        argv = [
            "roles",
            "--group",
            *map(str, self.primary),
            "--group",
            *map(str, self.secondary),
            "--html",
            str(dest),
        ]
        with patch("iraa.grant.infer") as cloud, patch("iraa.ollama.infer") as local:
            result = dispatch(parser().parse_args(argv))
            self.assertEqual(result["settings"], 2)
            self.assertEqual(result["groups"], 2)
            with self.assertRaises(FileExistsError):
                dispatch(parser().parse_args(argv))
            local.assert_not_called()
            cloud.assert_not_called()
        page = dest.read_text()
        data = json.loads(page.split('id="scores" type="application/json">')[1].split("</script>")[0])
        self.assertNotIn("innerHTML", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("worker_report", page)
        self.assertNotIn("advice", page)
        data["names"][MODEL.label] = "</script><script>alert(1)</script>"
        self.assertNotIn("<script>alert(1)", roles.render(data))
