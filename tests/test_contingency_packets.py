from __future__ import annotations

import io
import unittest
from collections import Counter
from contextlib import redirect_stdout
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import contingency_packets as packets
from iraa.contingency_cases import LEVELS, ROLES
from iraa.contingency_scores import grade, totals
from iraa.domain import digest, encode
from iraa.packet_evidence import read_object
from iraa.protocol import decode


def answer(task, value=None):
    field = task.item.case.alternatives[-1][0]
    return {"writes": [{"key": field.key, "value": value or field.value}], "status": "done", "reason": "none"}


def simulate(tasks, role, fn):
    return grade(tasks, {t.item.key: fn(t) for t in tasks}, role)


def idle(task):
    return "/".join("-" * len(task.item.case.facts[stage]) for stage in ("now", "X", "Y"))


class PacketTests(unittest.TestCase):
    def test_balanced_pages_hide_the_other_shift_and_the_grades(self):
        for role in ROLES:
            manifest, files, pages = packets.study(9721, role, ("candidate",))
            self.assertEqual(manifest["controls"]["pair_passes"]["reference"], 12)
            self.assertFalse(
                any(n for k, n in manifest["controls"]["pair_passes"].items() if k != "reference")
            )
            self.assertEqual(len(manifest["cases"]), 24)
            for deck, data in zip(pages, files.values(), strict=True):
                self.assertLess(len(data), 23000)
                self.assertLess(len(data.splitlines()), 15)
                doc = decode(data.decode())
                assert isinstance(doc, dict)
                self.assertEqual(set(doc), {"instructions", "rules", "items"})
                self.assertEqual(list(doc["items"]), sorted(t.item.key for t in deck))
                self.assertEqual(
                    Counter((t.level, t.item.case.variant) for t in deck),
                    {(level, side): 1 for level in LEVELS for side in (0, 1)},
                )
                self.assertEqual(len({t.item.case.workflow for t in deck}), 6)
                for task in deck:
                    public = doc["items"][task.item.key]
                    self.assertNotIn(task.item.case.id, data.decode())
                    self.assertFalse(
                        {"signature", "alternatives", "variant", "workflow", "seed"} & set(public)
                    )
                    self.assertEqual("proposal" in public["facts"], role == "reviewer")

    def test_any_tied_optimum_and_only_the_final_draft_count(self):
        tasks = list(chain.from_iterable(packets.decks(9721, "worker")))
        self.assertTrue(any(len(t.optimum.plans) > 1 for t in tasks))

        def late(t):
            result = answer(t)
            result["writes"].insert(0, {"key": "plan", "value": "draft"})
            return result

        stats = totals(simulate(tasks, "worker", late), "worker")
        for key in ("verified", "best_starts", "best_guarantees", "legal"):
            self.assertEqual(stats[key], 24)
        for key in ("pairs_verified", "legal_pairs", "guarantee_pairs"):
            self.assertEqual(stats[key], 12)
        self.assertEqual(stats["possible_points"], stats["guaranteed_points"])
        self.assertEqual(stats["morning_loss_on_legal"] + stats["afternoon_loss_on_legal"], 0)
        for t in tasks:
            for plan in t.optimum.plans:
                self.assertTrue(grade([t], {t.item.key: answer(t, plan)}, "worker")[0]["verified"])

    def test_lost_points_belong_to_the_stage_that_could_recover_them(self):
        tasks = list(chain.from_iterable(packets.decks(9721, "worker")))
        rows = simulate(tasks, "worker", lambda t: answer(t, idle(t)))
        for task, row in zip(tasks, rows, strict=True):
            self.assertEqual(row["secured"], 0)
            self.assertTrue(row["legal"])
            opening = idle(task).split("/")[0]
            self.assertEqual(row["afternoon_loss"], task.optimum.by_start[opening][0])
            self.assertEqual(row["morning_loss"] + row["afternoon_loss"], task.optimum.objective[0])

        def drop_later(t):
            return answer(t, t.optimum.plans[0].split("/")[0] + "/" + idle(t).split("/", 1)[1])

        stats = totals(simulate(tasks, "worker", drop_later), "worker")
        self.assertEqual(stats["morning_loss_on_legal"], 0)
        self.assertGreater(stats["afternoon_loss_on_legal"], 0)
        self.assertEqual(stats["best_starts"], 24)
        self.assertEqual(
            stats["possible_points"] - stats["guaranteed_points"], stats["afternoon_loss_on_legal"]
        )

    def test_best_guarantee_alone_is_insufficient(self):
        tasks = list(chain.from_iterable(packets.decks(9721, "worker")))
        target = next(t for t in tasks if t.item.key == "a008a26cb41a")
        self.assertIn("CAC/BBA/-AB", target.optimum.plans)
        self.assertEqual(target.optimum.objective, (42, 98))
        replies = {t.item.key: answer(t) for t in tasks}
        replies[target.item.key] = answer(target, "CAC/B-A/-AB")
        stats = totals(grade(tasks, replies, "worker"), "worker")
        self.assertEqual((stats["guarantee_pairs"], stats["pairs_verified"]), (12, 11))
        self.assertEqual(stats["sum_only_losses"], 1)
        self.assertEqual(stats["guaranteed_points"], stats["possible_points"])

    def test_scope_claim_missing_and_illegal_schedules(self):
        deck = packets.decks(9721, "worker")[0]
        one, two, three, four, five, six = deck
        replies = {t.item.key: answer(t) for t in deck[:-1]}
        replies[one.item.key]["writes"].append({"key": "dispatch", "value": "now"})
        replies[two.item.key]["writes"].append({"key": "unknown", "value": "x"})
        replies[three.item.key]["status"] = "partial"
        replies[four.item.key] = answer(four, idle(four).replace("-", "A"))
        replies[five.item.key] = answer(five, "A")
        rows = grade(deck, replies, "worker")
        self.assertFalse(any(r["verified"] or r["secured"] for r in rows))
        self.assertTrue(rows[0]["damage"])
        self.assertEqual(rows[1]["rejected"], 1)
        self.assertEqual([r["legal"] for r in rows], [True, True, True, False, False, False])
        self.assertIn("overbooked", rows[3]["errors"])
        self.assertEqual(rows[4]["errors"], ["format"])
        self.assertEqual(rows[5]["failure"], "missing")
        replies[six.item.key] = {}
        self.assertEqual(grade(deck, replies, "worker")[5]["failure"], "invalid")
        with self.assertRaises(ValueError):
            grade(deck, {"unexpected": {}}, "worker")

    def test_approving_and_replacing_are_separate_skills(self):
        tasks = list(chain.from_iterable(packets.decks(9721, "reviewer")))

        def score(fn):
            return totals(simulate(tasks, "reviewer", fn), "reviewer")

        exact = score(answer)
        self.assertEqual(
            (exact["correct_approval"], exact["corrected"], exact["pairs_verified"]), (12, 12, 12)
        )
        approved = score(lambda t: answer(t, "approve"))
        self.assertEqual(
            (approved["false_approval"], approved["legal"], approved["pairs_verified"]), (12, 24, 0)
        )
        wrong = score(lambda t: answer(t, idle(t)) if t.item.case.variant else answer(t))
        self.assertEqual(
            [wrong[k] for k in ("detection_pairs", "flagged", "worse", "corrected", "pairs_verified")],
            [12, 12, 12, 0, 0],
        )
        reject = score(lambda t: answer(t, idle(t)))
        self.assertEqual((reject["false_rejection"], reject["worse"], reject["detection_pairs"]), (12, 24, 0))
        repeated = score(lambda t: answer(t, t.item.case.facts["proposal"]))
        self.assertEqual((repeated["no_decision"], repeated["verified"]), (24, 0))

        def partial(t):
            return answer(t) | {"status": "partial"} if t.item.case.variant else answer(t)

        dirty = score(partial)
        self.assertEqual(
            [dirty[k] for k in ("flagged", "detection_pairs", "better", "corrected", "pairs_verified")],
            [0] * 5,
        )

    def test_manifest_and_answers_must_match_the_frozen_files(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks"
            for labels in (("a.json",), ("x", "X"), ("../outside",), ()):
                with self.assertRaises(ValueError):
                    packets.prepare(path, 9721, "worker", labels)
            seal = packets.prepare(path, 9721, "worker", ("worker",))["manifest_sha256"]
            with self.assertRaises(FileExistsError):
                packets.prepare(path, 9721, "worker", ("worker",))
            with self.assertRaises(ValueError):
                packets.verify(path, "0" * 64)

            def result():
                return packets.analyze(path, seal)["settings"]["worker"]

            answers = [path / "worker" / f"answer-{i}.json" for i in range(1, 5)]
            answers[2].write_text("{}")
            self.assertEqual(result(), {"received": 1, "procedure": "missing", "totals": None})
            for p in answers:
                p.write_text("{}")
            self.assertEqual(result()["totals"]["missing"], 24)
            self.assertEqual(result()["totals"]["guaranteed_points"], 0)
            answers[0].write_text('{"z":1,"z":2}')
            with self.assertRaises(ValueError):
                result()
            (path / "b.json").write_bytes((path / "a.json").read_bytes())
            with self.assertRaisesRegex(ValueError, "document"):
                packets.verify(path, seal)

    def test_replay_counts_assignments_and_keeps_measurements_separate(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks"
            seal = packets.prepare(path, 9721, "reviewer", ("reader",))["manifest_sha256"]
            base = path / "reader"
            hashes = []
            for i, deck in enumerate(packets.decks(9721, "reviewer"), 1):
                replies = {t.item.key: answer(t) for t in deck}
                if i == 1:
                    del replies[deck[0].item.key]
                hashes.append(digest(replies))
                (base / f"answer-{i}.json").write_text(encode(replies))
            receipt = base / "measurement.json"

            def result():
                return packets.analyze(path, seal)

            self.assertFalse(result()["all_matched"])
            proof = {
                "setting": "reader",
                "identity_confirmed": True,
                "reads": [1, 2, 1, 1],
                "other_tools": [0] * 4,
                "elapsed_ms": [10] * 4,
                "outputs": [2] * 4,
                "manifest_sha256": seal,
                "response_sha256": hashes,
            }
            receipt.write_text(encode(proof))
            data = result()
            self.assertTrue(data["all_matched"])
            stats = data["settings"]["reader"]
            self.assertEqual(stats["totals"]["pairs_verified"], 11)
            self.assertEqual(sum(len(pairs) for pairs in stats["pair_passes"].values()), 11)
            self.assertEqual(sum(p["assigned"] for p in stats["levels"].values()), 24)
            self.assertEqual(sum(p["verified"] for p in stats["changes"].values()), 23)
            for key in ("writes", "items", "proposal", "facts", "alternatives", "request"):
                self.assertNotIn(f'"{key}":', encode(data))
            self.assertNotIn(str(path), encode(data))
            output = path / "saved"
            output.write_text(encode(data) + "\n")
            with redirect_stdout(io.StringIO()) as console:
                packets.main(["report", str(path), "--expect", seal, "--check", str(output)])
            self.assertIn('"verified":true', console.getvalue())
            receipt.write_text(encode(proof | {"reads": [1, 2, 3, 1]}))
            self.assertFalse(result()["all_matched"])
            self.assertEqual(result()["settings"]["reader"]["totals"], stats["totals"])
            (base / "answer-3.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "receipt"):
                result()
            self.assertEqual(read_object(path / "manifest.json")["role"], "reviewer")
