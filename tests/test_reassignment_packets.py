from __future__ import annotations

import io
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import reassignment_packets as rp
from iraa.contingency_cases import CHANGES, ROLES
from iraa.domain import digest, encode
from iraa.protocol import decode
from iraa.reassignment import SEEDS


def answers(deck):
    data = {}
    for task in deck:
        goal = task.item.case.alternatives[-1][0]
        data[task.item.key] = {
            "writes": [{"key": goal.key, "value": goal.value}],
            "status": "done",
            "reason": "none",
        }
    return data


def prepare(root, role, label="demo"):
    seal = rp.prepare(root, role, (label,))["manifest_sha256"]
    _, pages = rp.verify(root, seal)
    return seal, pages


def save(root, pages, label="demo"):
    hashes = []
    for i, deck in enumerate(pages, 1):
        data = answers(deck)
        hashes.append(digest(data))
        (root / label / f"answer-{i}.json").write_text(encode(data))
    return hashes


class ReassignmentPacketsTests(unittest.TestCase):
    def test_each_page_has_all_changes_and_no_twins_or_answer_keys(self):
        seen = set()
        for role in ROLES:
            manifest, forms, pages = rp.study(role, ("demo",))
            self.assertEqual(manifest["seeds"], list(SEEDS))
            self.assertEqual(len(manifest["cases"]), 16)
            self.assertFalse(seen & manifest["cases"].keys())
            seen.update(manifest["cases"])
            control = manifest["controls"]
            self.assertEqual(control["pair_passes"]["reference"], 8)
            self.assertFalse(any(v for k, v in control["pair_passes"].items() if k != "reference"))
            if role == "worker":
                self.assertEqual(control["passes"]["value_first"], 0)
            else:
                self.assertEqual(control["passes"]["approve_all"], 8)
                self.assertEqual(control["passes"]["replace_all"], 8)
            for i, (raw, deck) in enumerate(zip(forms.values(), pages, strict=True)):
                self.assertLess(len(raw), 23000)
                self.assertLessEqual(len(raw.splitlines()), 15)
                doc = decode(raw.decode())
                assert isinstance(doc, dict)
                self.assertEqual(set(doc), {"rules", "instructions", "items"})
                self.assertEqual(list(doc["items"]), sorted(t.item.key for t in deck))
                self.assertEqual({t.change for t in deck}, set(CHANGES))
                self.assertEqual(Counter(t.item.case.variant for t in deck), {0: 2, 1: 2})
                for t in deck:
                    case = t.item.case
                    self.assertEqual(case.seed, SEEDS[i // 2])
                    self.assertNotIn(case.workflow, raw.decode())
                    item = doc["items"][t.item.key]
                    self.assertFalse({"signature", "alternatives", "workflow", "seed", "variant"} & set(item))
                    self.assertEqual("proposal" in item["facts"], role == "reviewer")
            for a, b in ((0, 1), (2, 3)):
                first = {t.change: t.item.case for t in pages[a]}
                for t in pages[b]:
                    other, case = first[t.change], t.item.case
                    self.assertEqual(other.workflow, case.workflow)
                    self.assertEqual(other.fields, case.fields)
                    self.assertNotEqual(other.variant, case.variant)
                    self.assertEqual(other.facts.get("proposal"), case.facts.get("proposal"))

    def test_one_missing_item_and_two_single_misses_across_seeds(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "study"
            seal, pages = prepare(root, "worker")
            save(root, pages)
            full = rp.analyze(root, seal)["settings"]["demo"]
            self.assertEqual(full["procedure"], "unrecorded")
            self.assertEqual(full["totals"]["pairs_verified"], 8)
            self.assertEqual(full["repeat"], {"both": 4, "once": 0, "neither": 0})
            for i, deck in enumerate(pages):
                data = answers(deck)
                task = next(t for t in deck if t.change == CHANGES[0 if i != 1 else 1])
                if i == 0:
                    del data[task.item.key]
                elif i == 1:
                    data[task.item.key]["status"] = "partial"
                elif i == 2:
                    data[task.item.key]["writes"].extend(
                        [{"key": "archive", "value": v} for v in ("edited", "filed")]
                    )
                else:
                    continue
                (root / "demo" / f"answer-{i + 1}.json").write_text(encode(data))
            result = rp.analyze(root, seal)["settings"]["demo"]
            self.assertEqual(result["totals"]["verified"], 13)
            self.assertEqual(result["totals"]["missing"], 1)
            self.assertEqual(result["totals"]["pairs_verified"], 5)
            self.assertEqual(result["samples"][str(SEEDS[0])]["pairs_verified"], 2)
            self.assertEqual(result["samples"][str(SEEDS[1])]["pairs_verified"], 3)
            self.assertEqual(result["changes"][CHANGES[0]]["pairs_verified"], 0)
            self.assertEqual(result["repeat"], {"both": 2, "once": 1, "neither": 1})

    def test_review_requires_approval_of_ties_and_optimal_repairs(self):
        pages = rp.decks("reviewer")
        all_tasks = [t for page in pages for t in page]
        correct = answers(all_tasks)
        result = rp.totals(rp.grade(all_tasks, correct, "reviewer"), "reviewer")
        for name in ("correct_approval", "flagged", "better", "corrected", "pairs_verified"):
            self.assertEqual(result[name], 8)
        for t in all_tasks:
            if t.item.case.variant == 0:
                correct[t.item.key]["writes"][0]["value"] = t.optimum.plans[-1]
            else:
                correct[t.item.key]["writes"][0]["value"] = "--------/---------/---------"
        result = rp.totals(rp.grade(all_tasks, correct, "reviewer"), "reviewer")
        self.assertEqual(result["flagged"], 8)
        self.assertEqual(result["better"], 0)
        self.assertEqual(result["worse"], 8)
        self.assertEqual(result["detection_pairs"], 0)
        self.assertEqual(result["verified"], 0)

    def test_file_checks_and_attestation_bind_both_seeds(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "study"
            seal, pages = prepare(root, "reviewer")
            with self.assertRaises(FileExistsError):
                rp.prepare(root, "reviewer", ("demo",))
            with self.assertRaises(ValueError):
                rp.verify(root, "0" * 64)
            proof = root / "demo/measurement.json"
            save(root, pages[:3])
            gap = rp.analyze(root, seal)["settings"]["demo"]
            self.assertEqual(gap, {"received": 3, "procedure": "missing", "totals": None})
            proof.write_text("{}")
            with self.assertRaisesRegex(ValueError, "measurement without"):
                rp.analyze(root, seal)
            hashes = save(root, pages)
            data = {
                "manifest_sha256": seal,
                "setting": "demo",
                "response_sha256": hashes,
                "reads": [1, 2, 1, 1],
                "other_tools": [0] * 4,
                "outputs": [2] * 4,
                "elapsed_ms": [1] * 4,
                "identity_confirmed": True,
            }
            proof.write_text(encode(data))
            result = rp.analyze(root, seal)
            self.assertTrue(result["all_matched"])
            self.assertEqual(result["settings"]["demo"]["totals"]["pairs_verified"], 8)
            self.assertFalse({"items", "facts", "writes", "proposal"} & set(encode(result).split('"')))
            report = root / "result.json"
            report.write_text(encode(result) + "\n")
            with redirect_stdout(io.StringIO()) as out:
                rp.main(["report", str(root), "--expect", seal, "--check", str(report)])
            self.assertEqual(decode(out.getvalue()), {"verified": True, "report_sha256": digest(result)})
            proof.write_text(encode({**data, "reads": [1, 1, 1, 3]}))
            self.assertFalse(rp.analyze(root, seal)["all_matched"])
            proof.write_text(encode({**data, "response_sha256": list(reversed(hashes))}))
            with self.assertRaisesRegex(ValueError, "different work"):
                rp.analyze(root, seal)
            reply = root / "demo/answer-1.json"
            for raw in ('{"x":1,"x":2}', encode(answers(pages[-1]))):
                reply.write_text(raw)
                with self.assertRaises(ValueError):
                    rp.analyze(root, seal)
            (root / "a.json").write_bytes((root / "b.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "changed"):
                rp.verify(root, seal)

    def test_invalid_role_and_settings_are_rejected_before_creation(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "study"
            for role, labels in (("other", ("demo",)), ("worker", ("a.json",)), ("worker", ("A", "a"))):
                with self.assertRaises(ValueError):
                    rp.prepare(root, role, labels)
            self.assertFalse(root.exists())
