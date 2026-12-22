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

from iraa import release_kit, release_packets
from iraa.release_desk import Desk, solve


class ReleaseKitTest(unittest.TestCase):
    def test_only_matching_participant_bytes_are_copied(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for role, size in [("worker", 6), ("reviewer", 8)]:
            for seed in (7, 9311, 9371, 9413):
                folder = root / f"{role}-{seed}"
                frozen = release_packets.prepare(folder, seed, role)
                data = release_kit.dataset(seed, role)
                self.assertEqual(data["manifest_sha256"], frozen["manifest_sha256"])
                self.assertEqual(len(data["titles"]), size)
                for form, name in zip(data["forms"], release_packets.NAMES, strict=True):
                    self.assertEqual(form["prompt"].encode(), (folder / name).read_bytes())
                    public = json.loads(form["prompt"])["items"]
                    self.assertEqual(set(form["tasks"]), set(public))
                    self.assertEqual({t["workflow"] for t in form["tasks"].values()}, set(data["titles"]))
                    for key, item in public.items():
                        self.assertTrue({"goals", "optimum", "workflow", "blocker"}.isdisjoint(item))
                        task = form["tasks"][key]
                        optimal = solve(Desk.from_facts(item["facts"])).fields()
                        self.assertEqual(task.get("optimum", task["goals"][0]), optimal)

    def test_local_script_and_payload_are_pinned(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            for role in ["worker", "reviewer"]:
                html = release_kit.render(9311, role)
                (code,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
                pin = base64.b64encode(sha256(code.encode()).digest()).decode()
                self.assertIn(f"script-src 'sha256-{pin}'", html)
                self.assertIn("default-src 'none'", html)
                self.assertNotRegex(html, r"(?i)<(?:link|script|form|img|iframe)[^>]+(?:src|action|href)=")
                self.assertNotRegex(code, r"innerHTML|eval\(|localStorage|sessionStorage|fetch\(|readText\(")
                (payload,) = re.findall(r'<script type="application/json" id="data">(.*?)</script>', html)
                self.assertEqual(json.loads(payload), release_kit.dataset(9311, role))

    def test_verification_rejects_wrong_seed_role_links_and_overwrites(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        target = root / "plan.html"
        link = root / "alias.html"
        cli = release_kit.main
        self.assertEqual(cli(["--role", "worker", "--html", str(target)]), 0)
        link.symlink_to(target)
        verify = ["--role", "worker", "--verify", str(target)]
        self.assertEqual(cli(verify), 0)
        self.assertEqual(cli(verify + ["--seed", "9371"]), 2)
        self.assertEqual(cli(["--verify", str(target)]), 2)
        self.assertEqual(cli(["--role", "worker", "--verify", str(link)]), 2)
        self.assertEqual(cli(["--html", str(target)]), 2)
        self.assertEqual(cli(verify), 0)
        for seed in (True, 2**53, -(2**53)):
            with self.assertRaises(ValueError):
                release_kit.dataset(seed, "worker")
