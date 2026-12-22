import base64
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from iraa import published
from iraa.cli import dispatch, parser
from iraa.domain import encode


class PublishedTest(unittest.TestCase):
    def results(self, *args):
        return dispatch(parser().parse_args(["results", *args]))

    def test_visible_counts_and_withheld_results_agree_with_individual_studies(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            summary = self.results()
            self.assertEqual(summary["distinct_work_and_review_inputs"], [80, 166])
            local = summary["groups"]["ollama/0.40.19"]
            hosted = summary["groups"]["openai/responses"]
            self.assertEqual((len(local), len(hosted)), (11, 5))
            self.assertEqual(local["qwen3.8:27b@medium"]["work"]["pairs"], [33, 42])
            self.assertEqual(local["qwen3.8:27b@medium"]["review"], {"pairs": None, "covered": [167, 168]})
            self.assertIsNone(local["gemma4:e2b@on"]["work"]["pairs"])
            self.assertEqual(hosted["gpt-6-luna@high"]["review"]["false_reject"], [9, 84])
            by_job = self.results("--task", "publication")["groups"]["ollama/0.40.19"]["gpt-oss:20b@low"]
            self.assertEqual(by_job["work"]["pairs"], [3, 3])
            self.assertEqual(by_job["review"]["pairs"], [0, 6])

    def test_discovery_keeps_interrupted_workers_and_intact_review_blocks_separate(self):
        data = self.results("--sample", "discovery")
        self.assertEqual(data["distinct_work_and_review_inputs"], [82, 168])
        group = data["groups"]["ollama/0.40.19"]
        self.assertEqual(len(group), 11)
        for effort in ("low", "medium"):
            worker = group[f"gpt-oss:20b@{effort}"]
            self.assertEqual(worker["work"], {"pairs": None, "covered": [83, 84]})
            self.assertIsNotNone(worker["review"]["pairs"])
        self.assertEqual(group["gpt-oss:20b@high"]["review"]["unanswered"], 166)
        self.assertEqual(group["qwen3.8:27b@low"]["review"]["pairs"], [49, 84])
        seat = self.results("--sample", "discovery", "--task", "fleet-route")
        low = seat["groups"]["ollama/0.40.19"]["qwen3.8:27b@low"]
        self.assertEqual((low["work"]["pairs"], low["review"]["pairs"]), ([1, 3], [5, 6]))
        self.assertEqual(low["work"]["false_done"][0], 3)

    def test_replication_counts_unreadable_verdicts_and_retains_zero_credit_jobs(self):
        data = self.results("--sample", "replication")
        self.assertEqual(data["distinct_work_and_review_inputs"], [84, 168])
        group = data["groups"]["ollama/0.40.19"]
        self.assertEqual(len(group), 11)
        self.assertEqual(sum(row["review"]["unanswered"] for row in group.values()), 740)
        self.assertEqual(group["qwen3.8:27b@medium"]["work"]["pairs"], [35, 42])
        self.assertEqual(group["qwen3.8:27b@low"]["review"]["pairs"], [54, 84])
        for job in ("receipt", "errands"):
            scores = self.results("--sample", "replication", "--task", job)
            rows = scores["groups"]["ollama/0.40.19"]
            self.assertTrue(all(row["work"]["pairs"] == [0, 3] for row in rows.values()))

    def test_validation_keeps_repeated_inputs_and_unanswered_reviews_in_the_counts(self):
        data = self.results("--sample", "validation")
        self.assertEqual(data["seeds"], [6601, 6611, 6629])
        self.assertEqual(data["distinct_work_and_review_inputs"], [82, 166])
        group = data["groups"]["ollama/0.40.19"]
        self.assertEqual(len(group), 11)
        self.assertEqual(sum(row["review"]["unanswered"] for row in group.values()), 732)
        self.assertEqual(group["qwen3.8:27b@medium"]["work"]["pairs"], [33, 42])
        self.assertEqual(group["qwen3.8:27b@low"]["review"]["pairs"], [50, 84])

    def test_public_samples_have_only_aggregates_and_no_user_paths(self):
        for name in published.SAMPLES:
            data = published.load(name)
            raw = encode(data)
            for key in ("context", "request", "response", "text", "facts", "output", "path", "writes"):
                self.assertNotIn(f'"{key}":', raw)
            self.assertNotIn("/home/", raw)
            for group in data["groups"]:
                for section in group["sections"]:
                    for row in section["rows"]:
                        self.assertEqual(set(row), {"label", "work", "review"})
                        for key in ("work", "review"):
                            for count in row[key].values():
                                cells = count if isinstance(count, list) else [count]
                                self.assertTrue(all(c is None or type(c) in (int, float) for c in cells))

    def test_catalog_keeps_sample_metadata_and_cell_counts_separate(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            data = self.results("--catalog", "--task", "reminder")
            self.assertEqual([s["sample"] for s in data["samples"]], list(published.SAMPLES))
            for entry in data["samples"]:
                self.assertEqual(entry, self.results("--sample", entry["sample"], "--task", "reminder"))

    def test_downloadable_catalog_matches_every_published_sample(self):
        page = Path(self.enterContext(tempfile.TemporaryDirectory())) / "catalog.html"
        with patch("socket.socket", side_effect=AssertionError("network")):
            self.results("--catalog", "--html", str(page))
        example = Path(__file__).resolve().parents[1] / "examples" / "results.html"
        self.assertEqual(page.read_bytes(), example.read_bytes())

    def test_catalog_verifies_every_sample_before_creating_a_file(self):
        page = Path(self.enterContext(tempfile.TemporaryDirectory())) / "study.html"
        with (
            patch("iraa.published.load", side_effect=[published.load("initial"), ValueError("changed")]),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            self.results("--catalog", "--html", str(page))
        self.assertFalse(page.exists())
        self.results("--catalog", "--task", "reminder", "--html", str(page))
        html = page.read_text(encoding="utf-8")
        self.assertIn('data-start="reminder"', html)
        self.assertIn("default-src 'none'", html)
        code = html.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", html)
        self.assertNotRegex(code, r"fetch\(|innerHTML|localStorage|sessionStorage|eval\(")
        with self.assertRaises(FileExistsError):
            self.results("--catalog", "--html", str(page))

    def test_lost_cases_and_invalid_replays_are_detected(self):
        data = published.load("initial")
        row = data["groups"][0]["sections"][2]["rows"][0]
        row["review"]["false_accept"] += 1
        with self.assertRaisesRegex(ValueError, "reconcile"):
            published.audit(data)
        with (
            patch("iraa.published.roles.build", return_value=data),
            self.assertRaisesRegex(ValueError, "replay differs"),
        ):
            self.results("--replay", "example")
        with (
            patch("pathlib.Path.read_text", return_value=encode(data)),
            self.assertRaisesRegex(ValueError, "results changed"),
        ):
            published.load("initial")

    def test_html_is_exclusive_and_checks_the_task_before_writing(self):
        page = Path(self.enterContext(tempfile.TemporaryDirectory())) / "result.html"
        with self.assertRaisesRegex(ValueError, "choose a task"):
            self.results("--task", "missing", "--html", str(page))
        self.assertFalse(page.exists())
        self.results("--html", str(page))
        self.assertIn("Score withheld", page.read_text())
        with self.assertRaises(FileExistsError):
            self.results("--html", str(page))
