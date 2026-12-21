import base64
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from iraa import packets, review_kit
from iraa.domain import digest, encode


class ReviewKitTest(unittest.TestCase):
    def test_public_prompts_are_byte_identical_to_each_blind_packet(self):
        for seed in (7, 29, 53, 8501, 25937):
            data = review_kit.dataset(seed)
            files = packets._documents(seed, "reviewer")
            self.assertEqual(data["manifest_sha256"], digest(files["manifest.json"]))
            expected = {}
            for i, group in enumerate(data["forms"], 1):
                self.assertEqual(group["prompt"], encode(files[f"packet-{i}.json"]))
                self.assertEqual(set(group["tasks"]), set(json.loads(group["prompt"])["items"]))
                self.assertEqual(len(group["tasks"]), 14)
                self.assertEqual(sum(t["expected"] == "accept" for t in group["tasks"].values()), 7)
                for row in group["tasks"].values():
                    expected.setdefault(row["workflow"], set()).add(row["expected"])
            self.assertEqual(set(expected), set(data["titles"]))
            self.assertTrue(all(v == {"accept", "reject"} for v in expected.values()))

    def test_page_loads_no_remote_scripts_and_embeds_the_scoring_key_separately(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            page = review_kit.render(8501)
        code = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
        self.assertEqual(len(code), 1)
        pin = base64.b64encode(sha256(code[0].encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotRegex(page, r"(?i)<(?:link|script|form|img|iframe)[^>]+(?:src|action|href)=")
        payload = re.findall(r'<script type="application/json" id="data">(.*?)</script>', page)
        self.assertEqual(list(map(json.loads, payload)), [review_kit.dataset(8501)])
        self.assertNotRegex(code[0], r"innerHTML|eval\(|localStorage|sessionStorage|fetch\(|readText\(")
        self.assertNotIn("{{dataset}}", page)
        self.assertIn("आज {{count}} दिन शेष हैं।", page)

    def test_create_only_artifact_and_offline_verification(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        path = str(root / "review.html")
        self.assertEqual(review_kit.main(["--html", path]), 0)
        self.assertEqual(review_kit.main(["--html", path]), 2)
        self.assertEqual(review_kit.main(["--verify", path]), 0)
        self.assertEqual(review_kit.main(["--verify", path, "--seed", "98"]), 2)
        Path(path).write_text("changed file")
        self.assertEqual(review_kit.main(["--verify", path]), 2)
        self.assertEqual(review_kit.main(["--html", path]), 2)
        self.assertEqual(Path(path).read_text(), "changed file")

    def test_untrusted_record_text_cannot_close_the_data_tag(self):
        evil = "</script><img src=x>"
        with patch("iraa.review_kit.dataset", return_value={"form": evil}):
            page = review_kit.render(8501)
        self.assertNotIn(evil, page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertIn(r"\u003c/script\u003e", page)


class WorkerKitTest(unittest.TestCase):
    def test_same_prompts_and_only_public_records_reach_both_chats(self):
        for seed in (7, 29, 53, review_kit.WORK_SEED):
            data = review_kit.dataset(seed, "worker")
            files = packets._documents(seed, "worker")
            self.assertEqual(data["role"], "worker")
            self.assertEqual(data["manifest_sha256"], digest(files["manifest.json"]))
            for i, group in enumerate(data["forms"], 1):
                self.assertEqual(group["prompt"], encode(files[f"packet-{i}.json"]))
                prompts = json.loads(group["prompt"])["items"]
                self.assertEqual(set(prompts), set(group["tasks"]))
                self.assertEqual(len(prompts), 14)
                for record in prompts.values():
                    self.assertTrue({"blocker", "goals", "skill", "workflow"}.isdisjoint(record))

    def test_no_network_and_script_pin_matches_worker_source(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            html = review_kit.render(8527, "worker")
        (code,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r"(?i)<(?:link|script|form|img|iframe)[^>]+(?:src|action|href)=")
        self.assertNotRegex(code, r"innerHTML|eval\(|localStorage|sessionStorage|fetch\(|readText\(")
        self.assertIn("Can the model finish the job?", html)
        self.assertNotIn("Which work should pass?", html)
        self.assertNotIn("{{role", html)

    def test_worker_file_uses_a_separate_seed_and_cannot_replace_or_verify_a_review(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        path = root / "work.html"
        self.assertEqual(review_kit.main(["--role", "worker", "--html", str(path)]), 0)
        contents = path.read_bytes()
        self.assertEqual(contents, review_kit.render(8527, "worker").encode())
        self.assertEqual(review_kit.main(["--role", "worker", "--verify", str(path)]), 0)
        self.assertEqual(review_kit.main(["--verify", str(path), "--seed", "8527"]), 2)
        self.assertEqual(review_kit.main(["--html", str(path)]), 2)
        self.assertEqual(path.read_bytes(), contents)
