import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from iraa import cutoff
from iraa.domain import digest, encode
from iraa.lookahead_audit import Reference
from iraa.shifts import Job, Seat, Shift, simulate, twins


class CutoffTest(unittest.TestCase):
    a = Seat("A", "routine", 15, 1, 0, 10)
    k = Seat("K", "fallback", 4, 2, 0, 7)

    def test_start_at_fifteen_can_cross_the_boundary_and_spend_the_fallback(self):
        shift = Shift((self.a, self.k), (Job("light", 2), Job("implementation", 2), Job("hard", 4)))
        results = cutoff.compare(shift)["rules"]
        expected = {
            "priority": ("AAK", "11,0", 1, 1, 0),
            "at_start": ("AK-", "13,2", 1, 0, 1),
            "after_cost": ("KK-", "15,0", 0, 0, 2),
        }
        for name, (trace, closing, crossed, low, borrowed) in expected.items():
            result = results[name]
            self.assertEqual((result["trace"], result["closing"]), (trace, closing))
            totals = result["counts"]
            self.assertEqual(totals["started_below"], low)
            self.assertEqual(totals["crossed"], crossed)
            self.assertEqual(totals["fallback_for_routine"], borrowed)
            self.assertEqual(result["lost_hard_minutes"], [3] if borrowed else [])

    def test_exact_floor_and_expiry_still_apply(self):
        shift = Shift(
            (replace(self.a, remaining=17), replace(self.k, until=2)),
            (Job("light", 2), Job("light", 1)),
        )
        self.assertEqual(cutoff.allocate(shift, "at_start").trace, "AA")
        self.assertEqual(cutoff.allocate(shift, "after_cost").trace, "A-")
        with self.assertRaisesRegex(ValueError, "unknown balance"):
            cutoff.allocate(shift, "unknown")

    def test_net_zero_hard_change_keeps_both_displaced_minutes(self):
        shift = Shift(
            (replace(self.a, remaining=14), replace(self.k, remaining=6)),
            (Job("light", 3), Job("hard", 6), Job("hard", 3)),
        )
        data = cutoff.compare(shift)["rules"]
        self.assertEqual(data["priority"]["trace"], "AK-")
        for name in ("at_start", "after_cost"):
            self.assertEqual(data[name]["trace"], "K-K")
            self.assertEqual(data[name]["lost_hard_minutes"], [2])
            self.assertEqual(data[name]["gained_hard_minutes"], [3])
            self.assertEqual(data[name]["counts"]["hard"], 1)

    def test_held_work_blocks_reviews_even_with_an_available_fallback(self):
        b = replace(self.a, id="B", remaining=12)
        shift = Shift(
            (replace(self.a, remaining=14), b, self.k),
            (Job("light", 5), Job("review", 2, 1)),
        )
        data = cutoff.compare(shift)["rules"]
        self.assertEqual(data["priority"]["trace"], "AB")
        self.assertEqual(data["after_cost"]["trace"], "--")
        self.assertEqual(data["after_cost"]["counts"]["groups_lost"], 1)
        self.assertEqual(data["after_cost"]["counts"]["reviews_lost"], 1)

    def test_replay_sees_the_requested_exclusions_and_rejects_a_mismatch(self):
        shift = Shift((self.a, self.k), (Job("light", 2),))
        choose = Mock(side_effect=[{"target": {"providerInstanceId": x}} for x in "AAK"])
        cutoff.compare(shift, Reference(dict, choose, "version"))
        for call, status in zip(choose.call_args_list, ["available", "available", "excluded"], strict=True):
            self.assertEqual([c["status"] for c in call.args[0]], [status, "available"])
        with self.assertRaisesRegex(ValueError, "selector disagrees"):
            cutoff.compare(shift, Reference(dict, Mock(return_value={"target": None}), "version"))

    def test_totals_conserve_job_identity_and_ample_capacity_control(self):
        data = cutoff.audit(211, 2)
        self.assertEqual(data["requested"], {"jobs": 288, "hard": 70, "reviews": 120, "groups": 70})
        self.assertEqual(data["checked_decisions"], 0)
        for group in data["settings"].values():
            self.assertEqual(group["at_start"]["started_below"], 0)
            self.assertEqual(group["after_cost"]["crossed"], 0)
            self.assertEqual(group["after_cost"]["started_below"], 0)
            for row in group.values():
                for key in data["requested"]:
                    initial = group["priority"][key]
                    self.assertEqual(row[key], initial + row[key + "_gained"] - row[key + "_lost"])
        for bad in json.loads("[-1, 1.2, true, 0]"):
            with self.assertRaises(ValueError):
                cutoff.audit(211, bad)

    def test_saved_queue_reuses_input_checks_and_exact_baseline(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        snapshot = root / "shift.json"
        shift = twins(88, "active")[0]
        snapshot.write_text(encode(shift.facts()))
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(cutoff.main(["--snapshot", str(snapshot)]), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["snapshot_sha256"], digest(shift.facts()))
        self.assertEqual(report["rules"]["priority"]["trace"], simulate(shift).trace)
        snapshot.write_text('{"jobs": [], "jobs": []}')
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cutoff.main(["--snapshot", str(snapshot)]), 2)
