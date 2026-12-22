from __future__ import annotations

import base64
import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iraa import compare
from iraa.domain import encode

REPORTS = Path(__file__).resolve().parents[1] / "docs"


class CompareTests(unittest.TestCase):
    def test_the_same_documents_and_counts_as_the_published_studies(self):
        data = compare.dataset(REPORTS)
        self.assertEqual(data["order"], ["astra", "opus", "sonnet", "neon", "helium"])
        self.assertEqual(len({p["id"] for p in data["samples"]}), 7)
        expected = {
            "worker": [17, 18, 18, 17, 12],
            "reviewer": [23, 24, 24, 24, 24],
            "research": [12, 12, 12, 12, 12],
        }
        for role, scores in expected.items():
            packets = [p for p in data["samples"] if p["kit"]["role"] == role]
            self.assertEqual(
                [sum(p["scores"][k]["totals"]["pairs_verified"] for p in packets) for k in data["order"]],
                scores,
            )
            for p in packets:
                for form in p["kit"]["forms"]:
                    doc = json.loads(form["prompt"])
                    self.assertEqual(set(doc["items"]), set(form["tasks"]))
                    self.assertNotRegex(
                        form["prompt"],
                        r'"(?:blocker|goals|seed|workflow|manifest_sha256|participants|answers)"\s*:',
                    )
                for row in p["scores"].values():
                    self.assertEqual(row["totals"]["pairs"], len(p["kit"]["titles"]))
                    self.assertEqual(
                        row["totals"]["assigned"], sum(len(f["tasks"]) for f in p["kit"]["forms"])
                    )
                    self.assertTrue(set(row) >= {"totals", "procedure", "elapsed_ms", "output_tokens"})

    def test_self_contained_offline_script_and_no_raw_inputs(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            html = compare.render(REPORTS)
        (code,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r"(?i)<(?:link|script|form|img|iframe)[^>]+(?:src|action|href)=")
        self.assertNotRegex(code, r"innerHTML|eval\(|localStorage|sessionStorage|fetch\(|readText\(")
        (payload,) = re.findall(r'<script type="application/json" id="study">(.*?)</script>', html)
        self.assertEqual(json.loads(payload), compare.dataset(REPORTS))
        self.assertNotRegex(
            payload, r"(?i)(?:/home/|childThreadId|childRunId|response_sha256|answers?-\d\.json)"
        )
        self.assertNotIn("<", payload)

    def test_practice_exercises_use_one_seed_and_no_published_scores(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        target = root / "trial.html"
        args = ["--practice-seed", "0"]
        out = io.StringIO()
        with redirect_stdout(out):
            compare.main([*args, "--html", str(target)])
            compare.main([*args, "--verify", str(target)])
        html = target.read_text()
        (payload,) = re.findall(r'<script type="application/json" id="study">(.*?)</script>', html)
        practice = json.loads(payload)
        self.assertEqual(practice["order"], [])
        self.assertEqual(practice["sources"], {})
        self.assertEqual([p["kit"]["role"] for p in practice["samples"]], ["staff", "staff_review"])
        for p in practice["samples"]:
            self.assertEqual(p["kit"]["seed"], 0)
            self.assertEqual(len(p["kit"]["forms"]), 4)
            self.assertFalse(p["scores"])
        for record in out.getvalue().splitlines():
            self.assertEqual(json.loads(record)["practice_seed"], 0)
        with self.assertRaisesRegex(ValueError, "seed"):
            compare.practice(2**53)

    def test_no_mixed_results_or_overwritten_files(self):
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        base = Path(self.enterContext(TemporaryDirectory()))
        for name in compare.SEALS:
            path = base / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((REPORTS / name).read_bytes())
        out = base / "offline.html"
        args = ["--reports", str(base)]
        compare.main([*args, "--html", str(out)])
        original = out.read_bytes()
        compare.main([*args, "--verify", str(out)])
        with self.assertRaises(SystemExit):
            compare.main([*args, "--html", str(out)])
        bad = base / "RELEASE_RESULTS.json"
        data = json.loads(bad.read_bytes())
        data["settings"]["astra"]["worker"]["packets"][0]["totals"]["pairs_verified"] = 999
        bad.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "comparison data"):
            compare.dataset(base)
        self.assertEqual(out.read_bytes(), original)
        link = base / "link.html"
        link.symlink_to(out)
        with self.assertRaises(SystemExit):
            compare.main(["--reports", str(REPORTS), "--verify", str(link)])
