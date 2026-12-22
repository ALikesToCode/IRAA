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

from iraa import showcase_kit, showcase_packets
from tests.test_showcases import independent


class ShowcaseKitTests(unittest.TestCase):
    def test_prompts_match_private_files_and_hide_answer_keys(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for n, seeds in enumerate([showcase_packets.SEEDS, (-7,), (0, 16)]):
            path = root / str(n)
            proof = showcase_packets.prepare(path, seeds)
            data = showcase_kit.dataset(seeds)
            self.assertEqual(data["manifest_sha256"], proof["manifest_sha256"])
            self.assertEqual(len(data["titles"]), 4 * len(seeds))
            self.assertEqual(data["seeds"], list(seeds))
            for form, name in zip(data["forms"], showcase_packets.NAMES, strict=True):
                self.assertEqual(form["prompt"].encode(), (path / name).read_bytes())
                doc = json.loads(form["prompt"])
                self.assertEqual(set(doc), {"instructions", "items", "research_rules"})
                self.assertEqual(set(form["tasks"]), set(doc["items"]))
                self.assertEqual(set(data["titles"]), {t["workflow"] for t in form["tasks"].values()})
                for key, row in doc["items"].items():
                    self.assertTrue({"goals", "workflow", "seed", "change", "blocker"}.isdisjoint(row))
                    self.assertEqual(form["tasks"][key]["goals"], [independent(row["facts"])])

    def test_offline_only(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            html = showcase_kit.render()
        (code,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r"(?i)<(?:link|script|form|img|iframe)[^>]+(?:src|action|href)=")
        self.assertNotRegex(code, r"innerHTML|eval\(|localStorage|sessionStorage|fetch\(|readText\(")
        (payload,) = re.findall(r'<script type="application/json" id="data">(.*?)</script>', html)
        self.assertEqual(json.loads(payload), showcase_kit.dataset())

    def test_seed_and_file_boundaries(self):
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        page = root / "choose.html"
        link = root / "other.html"
        cli = showcase_kit.main
        args = ["--seed", "0", "--seed", "-15"]
        self.assertEqual(cli(["--html", str(page), *args]), 0)
        link.symlink_to(page)
        self.assertEqual(cli(["--html", str(page)]), 2)
        self.assertEqual(cli(["--verify", str(page)]), 2)
        self.assertEqual(cli(["--verify", str(link), *args]), 2)
        self.assertEqual(cli(["--verify", str(page), *args]), 0)
        self.assertEqual(cli(["--verify", str(page), *args, "--seed", "0"]), 2)
        for seeds in ((True,), (), (2**53,), (-(2**53),)):
            with self.assertRaises(ValueError):
                showcase_kit.dataset(seeds)
