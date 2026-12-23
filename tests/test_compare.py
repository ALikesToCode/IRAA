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
from iraa.domain import digest, encode

REPORTS = Path(__file__).resolve().parents[1] / "docs"


class CompareTests(unittest.TestCase):
    def test_the_same_documents_and_counts_as_the_published_studies(self):
        data = compare.dataset(REPORTS)
        self.assertEqual(data["order"], ["astra", "opus", "sonnet", "neon", "helium"])
        self.assertEqual(len({p["id"] for p in data["samples"]}), 17)
        self.assertEqual(data["samples"][0]["id"], "triage")
        expected = {
            "worker": [17, 18, 18, 17, 12],
            "reviewer": [23, 24, 24, 24, 24],
            "research": [12, 12, 12, 12, 12],
            "staff": [22, 22, 24, 24, 22],
            "staff_review": [None, 23, 24, 24, 21],
            "reassign": [None, 8, 5, 8, 4],
            "reassign_review": [None, 8, 8, 7, 7],
            "booking": [None, 12, 12, 11, 12],
            "attendance": [None, 12, 11, 12, 12],
            "gradebook": [None, 12, 11, 12, 7],
            "triage": [None, 11, 9, 10, 6],
        }
        self.assertEqual({p["kit"]["role"] for p in data["samples"]}, set(expected))
        for role, scores in expected.items():
            packets = [p for p in data["samples"] if p["kit"]["role"] == role]
            self.assertEqual(
                [
                    None
                    if any(p["scores"][k]["procedure"] == "missing" for p in packets)
                    else sum(p["scores"][k]["totals"]["pairs_verified"] for p in packets)
                    for k in data["order"]
                ],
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
                    if row["procedure"] == "missing":
                        self.assertIsNone(row["totals"])
                        self.assertEqual(set(row), {"procedure", "received", "totals"})
                        continue
                    self.assertEqual(row["totals"]["pairs"], len(p["kit"]["titles"]))
                    self.assertLessEqual(set(row["missed"]), set(p["kit"]["titles"]))
                    self.assertEqual(
                        len(set(row["missed"])),
                        row["totals"]["pairs"] - row["totals"]["pairs_verified"],
                    )
                    self.assertEqual(
                        row["totals"]["assigned"], sum(len(f["tasks"]) for f in p["kit"]["forms"])
                    )
                    self.assertTrue(set(row) >= {"totals", "procedure", "elapsed_ms", "output_tokens"})

    def test_pair_keys_must_match_the_sample_and_number_of_failures(self):
        kit = {"titles": {"a": "A", "b": "B"}}
        row = {"procedure": "matched", "totals": {"pairs": 2, "pairs_verified": 0}}
        self.assertEqual(compare._align(kit, row, ["a", "b"])["missed"], ["a", "b"])
        for missed in (None, ["a"], ["a", "a"], ["a", "c"]):
            with self.subTest(missed=missed), self.assertRaisesRegex(ValueError, "pair outcomes"):
                compare._align(kit, row, missed)
        with self.assertRaisesRegex(ValueError, "incomplete packet"):
            compare._align(kit, {"procedure": "missing"}, [])

    def test_pair_list_must_cover_the_exact_published_samples(self):
        with self.assertRaisesRegex(ValueError, "different results"):
            compare._add_pairs([], {"format": "unknown", "sources": {}})
        replay = json.loads((REPORTS / "PAIR_RESULTS.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "unexpected list"):
            compare._add_pairs([], replay)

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

    def test_triage_preserves_all_tied_goals_outside_the_prompt(self):
        from iraa import triage_packets

        root = Path(self.enterContext(TemporaryDirectory()))
        target = root / "triage.html"
        with redirect_stdout(io.StringIO()):
            compare.main(["--triage", "--html", str(target)])
            compare.main(["--triage", "--verify", str(target)])
        (payload,) = re.findall(
            r'<script type="application/json" id="study">(.*?)</script>', target.read_text()
        )
        data = json.loads(payload)
        self.assertEqual((data["order"], data["sources"]), ([], {}))
        (sample,) = data["samples"]
        kit = sample["kit"]
        self.assertEqual((sample["scores"], kit["role"], len(kit["titles"])), ({}, "triage", 12))
        manifest, files, pages = triage_packets.study(("practice",))
        self.assertEqual(kit["manifest_sha256"], digest(manifest))
        for label, form, page in zip(triage_packets.FILES, kit["forms"], pages, strict=True):
            self.assertEqual(form["prompt"].encode(), files[label])
            for task in page:
                goals = [{"tree": tree} for tree in task.table.solution.trees]
                self.assertEqual(form["tasks"][task.item.key]["goals"], goals)
                for goal in goals:
                    self.assertNotIn(goal["tree"], form["prompt"])
        with self.assertRaisesRegex(ValueError, "triage"):
            compare.render(root, triage=True, practice_seed=0)

    def test_gradebook_preserves_all_tied_goals_outside_the_prompt(self):
        from iraa import gradebook_packets

        root = Path(self.enterContext(TemporaryDirectory()))
        target = root / "gradebook.html"
        with redirect_stdout(io.StringIO()):
            compare.main(["--gradebook", "--html", str(target)])
            compare.main(["--gradebook", "--verify", str(target)])
        (payload,) = re.findall(
            r'<script type="application/json" id="study">(.*?)</script>', target.read_text()
        )
        data = json.loads(payload)
        self.assertEqual((data["order"], data["sources"]), ([], {}))
        (sample,) = data["samples"]
        kit = sample["kit"]
        self.assertEqual((sample["scores"], kit["role"], len(kit["titles"])), ({}, "gradebook", 12))
        manifest, files, pages = gradebook_packets.study(("practice",))
        self.assertEqual(kit["manifest_sha256"], digest(manifest))
        for label, form, page in zip(gradebook_packets.FILES, kit["forms"], pages, strict=True):
            self.assertEqual(form["prompt"].encode(), files[label])
            for task in page:
                goals = [task.subject.goal(test) for test in task.subject.solution.shortest]
                self.assertEqual(form["tasks"][task.item.key]["goals"], goals)
                for goal in goals:
                    self.assertNotIn(goal["test"], form["prompt"])
        with self.assertRaisesRegex(ValueError, "gradebook"):
            compare.render(root, gradebook=True, practice_seed=0)

    def test_attendance_checks_the_frozen_notices_and_keeps_the_key_local(self):
        from iraa import attendance_packets

        root = Path(self.enterContext(TemporaryDirectory()))
        target = root / "attendance.html"
        with redirect_stdout(io.StringIO()):
            compare.main(["--attendance", "--html", str(target)])
            compare.main(["--attendance", "--verify", str(target)])
        (payload,) = re.findall(
            r'<script type="application/json" id="study">(.*?)</script>', target.read_text()
        )
        data = json.loads(payload)
        self.assertEqual((data["order"], data["sources"]), ([], {}))
        (sample,) = data["samples"]
        kit = sample["kit"]
        self.assertEqual((sample["scores"], kit["role"], len(kit["titles"])), ({}, "attendance", 12))
        manifest, files, decks = attendance_packets.study(("practice",))
        self.assertEqual(kit["manifest_sha256"], digest(manifest))
        for label, form, page in zip(attendance_packets.FILES, kit["forms"], decks, strict=True):
            self.assertEqual(form["prompt"].encode(), files[label])
            for t in page:
                task = form["tasks"][t.item.key]
                self.assertEqual(task["counts"], t.claim.evidence.counts)
                self.assertEqual(task["goals"], [t.claim.goal()])
                self.assertNotIn(task["workflow"], form["prompt"])
        with self.assertRaisesRegex(ValueError, "attendance"):
            compare.render(root, attendance=True, bookings=True)

    def test_bookings_use_the_four_original_documents_without_published_scores(self):
        from iraa import booking_packets

        root = Path(self.enterContext(TemporaryDirectory()))
        out = root / "bookings.html"
        with redirect_stdout(io.StringIO()):
            compare.main(["--bookings", "--html", str(out)])
            compare.main(["--bookings", "--verify", str(out)])
        (payload,) = re.findall(r'<script type="application/json" id="study">(.*?)</script>', out.read_text())
        data = json.loads(payload)
        self.assertEqual(data["order"], [])
        self.assertEqual(data["sources"], {})
        (sample,) = data["samples"]
        self.assertEqual(sample["scores"], {})
        kit = sample["kit"]
        self.assertEqual(kit["role"], "booking")
        self.assertEqual(len(kit["titles"]), 12)
        manifest, files, _ = booking_packets.study(("practice",))
        self.assertEqual(kit["manifest_sha256"], digest(manifest))
        self.assertEqual(
            [f["prompt"].encode() for f in kit["forms"]], [files[k] for k in booking_packets.FILES]
        )

    def test_hard_practice_uses_frozen_prompts_without_published_scores(self):
        from iraa import reassignment_packets

        root = Path(self.enterContext(TemporaryDirectory()))
        out = root / "practice.html"
        with redirect_stdout(io.StringIO()):
            compare.main(["--reassignment", "--html", str(out)])
            compare.main(["--reassignment", "--verify", str(out)])
        page = out.read_text()
        (payload,) = re.findall(r'<script type="application/json" id="study">(.*?)</script>', page)
        data = json.loads(payload)
        self.assertEqual(data, compare.reassignments())
        self.assertEqual(data["order"], [])
        self.assertEqual(data["sources"], {})
        self.assertLess(out.stat().st_size, 3_000_000)
        for sample, role in zip(data["samples"], ("worker", "reviewer"), strict=True):
            kit = sample["kit"]
            self.assertFalse(sample["scores"])
            self.assertEqual(kit["seeds"], [9811, 9833])
            self.assertEqual(len(kit["titles"]), 8)
            self.assertEqual(len(set(kit["titles"].values())), 8)
            manifest, files, decks = reassignment_packets.study(role, ("practice",))
            self.assertEqual(kit["manifest_sha256"], digest(manifest))
            for form, raw, deck in zip(kit["forms"], files.values(), decks, strict=True):
                self.assertEqual(form["prompt"].encode(), raw)
                self.assertEqual(len(form["tasks"]), 4)
                for t in deck:
                    record = form["tasks"][t.item.key]
                    self.assertEqual(record["seed"], t.item.case.seed)
                    self.assertEqual(len(record["guarantees"]), len(t.optimum.by_start))
                    self.assertNotIn(t.item.case.workflow, form["prompt"])
        with self.assertRaises(ValueError):
            compare.render(root, practice_seed=0, reassignment=True)

    def test_missing_document_withholds_the_score_and_usage(self):
        row = {"received": 3, "procedure": "missing", "totals": None}
        self.assertEqual(compare._row({**row, "elapsed_ms": 1, "output_tokens": 100}), row)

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
