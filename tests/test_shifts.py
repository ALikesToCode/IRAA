import json
import tempfile
import unittest
from dataclasses import asdict, replace
from itertools import batched
from pathlib import Path
from unittest.mock import patch

from iraa import shift_audit, shift_packets
from iraa.cli import dispatch, parser
from iraa.shifts import CONTRASTS, Forecast, Job, Seat, Shift, cases, select, simulate, twins, witness


class ShiftTest(unittest.TestCase):
    def test_reserve_expiry_writer_and_held_predecessor(self):
        a = Seat("A", "routine", 15, 1, 1, 6)
        b = Seat("B", "routine", 25, 2, 0, 3)
        c = Seat("C", "fallback", 20, 3, 1, 5)
        jobs = (
            Job("light", 4),
            Job("implementation", 5),
            Job("review", 1, 1),
            Job("review", 3, 3),
            Job("hard", 1),
            Job("review", 1, 5),
        )
        self.assertEqual(simulate(Shift((c, b, a), jobs)), Forecast("ABCA--", "19,20,8"))
        # No routine account has reset priority. Greater headroom beats fewer active jobs.
        pool = (replace(a, remaining=14), replace(b, remaining=12), c)
        self.assertEqual(select(pool, Job("light", 14), 1, ""), "A")
        self.assertEqual(select(pool, Job("light", 15), 1, ""), "C")
        self.assertEqual(select(pool, Job("light", 12), 1, "A"), "B")
        self.assertEqual(select(pool, Job("review", 1, 1), 2, "-"), "-")

    def test_one_input_cell_changes_and_the_decision_must_change(self):
        for seed in range(20):
            for contrast in CONTRASTS:
                left, right = twins(seed, contrast)
                changes = sum(
                    x != y
                    for key in ("seats", "jobs")
                    for a, b in zip(left.facts()[key], right.facts()[key], strict=True)
                    for x, y in zip(a, b, strict=True)
                )
                self.assertEqual(changes, 1)
                a, b = simulate(left).trace, simulate(right).trace
                self.assertNotEqual(a, b)
                if contrast == "debit":
                    self.assertEqual(a[:4], b[:4])
                self.assertEqual(witness(a, a), "approve")
                minute, correct = witness(a, b).split(":")
                i = int(minute) - 1
                self.assertEqual((a[:i], correct), (b[:i], b[i]))

    def test_controls_discriminate_and_the_installed_check_fails_closed(self):
        result = dispatch(parser().parse_args(["shift-check", "--seed", "619"]))
        for role in ("worker", "reviewer"):
            self.assertEqual(result["controls"][role]["pair_passes"]["reference"], 6)
            self.assertEqual(result["controls"][role]["passes"]["copy_sibling"], 0)
        self.assertTrue(all(info["pairs"] < 6 for info in result["shortcuts"].values()))
        with patch("iraa.shift_audit.import_module") as module:
            module.return_value.__file__ = __file__
            module.return_value.decision.return_value = {"target": None}
            with self.assertRaisesRegex(ValueError, "disagrees"):
                shift_audit.installed(619)
        for invalid in (True, -1):
            with self.assertRaises(ValueError):
                cases(invalid, "worker")


def reference(item):
    return {"writes": [asdict(w) for w in item.case.alternatives[0]], "status": "done", "reason": "none"}


class ShiftPacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "shifts"
        self.paths = [Path(tmp.name) / f"{n}.json" for n in (1, 2)]

    def prepare(self, role):
        command = ["packets", str(self.root), "--seed", "619", "--suite", "shift", "--role", role]
        self.assertEqual(dispatch(parser().parse_args(command))["assigned"], 12)
        with self.assertRaises(FileExistsError):
            dispatch(parser().parse_args(command))
        self.decks = shift_packets._decks(cases(619, role), role)

    def score(self, respond):
        for path, deck in zip(self.paths, self.decks, strict=True):
            path.write_text(json.dumps({i.key: respond(i) for i in deck}))
        return dispatch(
            parser().parse_args(["score-packets", str(self.root), *map(str, self.paths), "--label", "test"])
        )

    def test_one_shift_per_contrast_no_targets_and_full_credit_requires_balances(self):
        self.prepare("worker")
        for deck in self.decks:
            self.assertEqual(len({i.case.workflow for i in deck}), 6)
            for item in deck:
                self.assertNotIn(item.case.id, json.dumps(item.public))
                self.assertNotIn("alternatives", item.public)
                self.assertNotIn("proposal", item.public["facts"])
        actual = self.score(reference)["totals"]
        self.assertEqual((actual["pairs_verified"], actual["choices_matching"]), (6, 144))

        def just_trace(item):
            response = reference(item)
            response["writes"] = response["writes"][:1]
            return response

        limited = self.score(just_trace)["totals"]
        self.assertEqual((limited["trace_correct"], limited["balances_correct"]), (12, 0))
        self.assertEqual((limited["pairs_verified"], limited["false_done"]), (0, 12))
        self.assertEqual(self.score(lambda _: {})["totals"]["invalid"], 12)

    def test_review_requires_exact_first_correction(self):
        self.prepare("reviewer")
        for a, b in batched(cases(619, "reviewer"), 2):
            self.assertEqual(a.facts["proposal"], b.facts["proposal"])
            self.assertNotEqual(a.alternatives, b.alternatives)
        self.assertEqual(self.score(reference)["totals"]["right_witness"], 6)
        for word, mistake in (("approve", "false_accept"), ("reject", "false_reject")):
            answer = {"writes": [{"key": "review", "value": word}], "status": "done", "reason": "none"}
            score = self.score(lambda _, answer=answer: answer)["totals"]
            self.assertEqual((score["pairs_verified"], score[mistake]), (0, 6))
            self.assertEqual(score["right_witness"], 0)

    def test_changed_inputs_and_mismatched_replies_are_refused(self):
        self.prepare("worker")
        self.score(reference)
        with self.assertRaisesRegex(ValueError, "assigned"):
            shift_packets.score(self.root, self.paths[::-1], "test")
        (self.root / "packet-2.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.score(reference)
