import unittest
from dataclasses import replace
from unittest.mock import Mock

from iraa.lookahead import Switch, forecast, transfer
from iraa.lookahead_audit import Reference, audit, differences, verify
from iraa.review_paths import schedule
from iraa.shifts import CONTRASTS, Job, Seat, Shift, twins


class LookaheadTest(unittest.TestCase):
    first = Seat("A", "routine", 20, 1, 0, 5)
    second = Seat("B", "routine", 16, 2, 0, 2)
    spare = Seat("F", "fallback", 1, 3, 0, 5)
    jobs = (Job("light", 5), Job("review", 3, 1))
    shift = Shift((first, second, spare), jobs)

    def test_routine_switch_saves_a_review_but_loses_it_on_the_changed_shift(self):
        base, other = forecast(self.shift)
        self.assertEqual((base.plan.trace, other.plan.trace), ("A-", "BA"))
        self.assertEqual(other.change, Switch(1, "A", "B"))
        self.assertEqual(differences(base, other)["groups_gained"], 1)
        stale = Shift((replace(self.first, until=2), replace(self.second, until=5), self.spare), self.jobs)
        baseline, revised = forecast(stale)
        self.assertEqual(baseline, revised)
        proposal = transfer(stale, other.change)
        self.assertEqual(proposal.plan.trace, "B-")
        self.assertEqual(differences(baseline, proposal)["groups_lost"], 1)
        self.assertEqual(transfer(stale, Switch(1, "B", "A")), baseline)
        self.assertEqual(transfer(stale, Switch(1, "A", "F")), baseline)

    def test_preserve_hard_capacity_without_borrowing_more(self):
        seats = (self.first, self.second, replace(self.spare, remaining=4))
        shift = Shift(seats, self.jobs + (Job("hard", 4),))
        first, second = forecast(shift)
        self.assertEqual(first.plan.trace, "AF-")
        # BAF would fill the hard job but debit one extra fallback point.
        self.assertEqual(first, second)
        safe = replace(shift, jobs=self.jobs + (Job("hard", 3),))
        first, second = forecast(safe)
        self.assertEqual((first.plan.trace, second.plan.trace), ("AF-", "BAF"))
        self.assertEqual(second.plan.hard, {3})
        self.assertEqual(first.fallback_points, second.fallback_points)
        with self.assertRaisesRegex(ValueError, "one fallback"):
            forecast(Shift(seats[:2], self.jobs))

    def test_all_eligible_suggestions_improve_coverage_without_displacing_work(self):
        for key in CONTRASTS:
            for seed in range(10):
                for shift in twins(seed, key):
                    before, after = forecast(shift)
                    self.assertEqual(before.plan, schedule(shift, "distinct"))
                    self.assertEqual(transfer(shift, after.change), after)
                    self.assertFalse(after.plan.returns | after.plan.reused)
                    self.assertLessEqual(after.fallback_points, before.fallback_points)
                    self.assertLessEqual(before.assigned, after.assigned)
                    self.assertEqual(before.assigned == after.assigned, after.change is None)
        result = audit(91, 3)
        self.assertEqual(result["shifts"], 36)
        for rule in result["rules"].values():
            for key in ("jobs", "reviews", "hard", "groups"):
                initial = result["rules"]["baseline"][key]
                self.assertEqual(rule[key], initial + rule[f"{key}_gained"] - rule[f"{key}_lost"])
        with self.assertRaises(ValueError):
            audit(72, True)

    def test_selector_replay_honors_exclusions_and_fails_on_mismatch(self):
        _, planned = forecast(self.shift)
        selector = Mock(side_effect=[{"target": {"providerInstanceId": letter}} for letter in "BA"])
        verify(self.shift, planned, Reference(dict, selector, "version"))
        for call, expected in zip(selector.call_args_list, ("B", "A"), strict=True):
            choices = call.args[0]
            self.assertEqual([s["instance"] for s in choices if s["status"] == "available"], [expected])
        with self.assertRaisesRegex(ValueError, "minute 1"):
            verify(self.shift, planned, Reference(dict, Mock(return_value={"target": None}), "version"))
