import unittest
from dataclasses import asdict, astuple, replace

from iraa.workshop.cases import EDITS, pair
from iraa.workshop.checks import verify
from iraa.workshop.coverage import placements, solve
from iraa.workshop.world import Job


def differences(a, b):
    if isinstance(a, dict):
        assert a.keys() == b.keys()
        return sum(differences(a[key], b[key]) for key in a)
    if isinstance(a, tuple):
        return sum(differences(u, v) for u, v in zip(a, b, strict=True))
    return int(a != b)


class DistrictPairsTests(unittest.TestCase):
    def test_one_change_swaps_the_required_decision(self):
        for change in EDITS:
            with self.subTest(change=change):
                case = pair(10453, change)
                left, right = case.jobs
                self.assertEqual(differences(asdict(left), asdict(right)), 1)
                best = solve(left.area)
                other = solve(right.area)
                if change == "receipt":
                    self.assertEqual(left.area, right.area)
                    self.assertEqual((left.outcome, right.outcome), ("recorded", "reroute"))
                else:
                    self.assertLess(other.guarantee, best.guarantee)
                    for a in best.choices:
                        for b in other.choices:
                            self.assertGreaterEqual(len(set(a) - set(b)), 2)
                for job, answer in zip(case.jobs, (best, other), strict=True):
                    area = job.area
                    inputs = area.sheets(), area.reserve, area.teams, area.budget
                    self.assertEqual(verify(*inputs), astuple(answer))
                    for sites in answer.choices:
                        first = placements(area, sites, job.first)
                        next_order = placements(area, sites, job.revised)
                        for team, served in first.items():
                            if served == max(first.values()):
                                self.assertLess(next_order[team], max(next_order.values()))

    def test_no_unknown_order(self):
        job = pair(10453, "approval").jobs[0]
        for change in ({"issue": True}, {"first": job.revised}, {"revised": "lost"}, {"outcome": "other"}):
            with self.assertRaises(ValueError):
                replace(job, **change)

    def test_deterministic_and_distinct(self):
        left = pair(10301, "approval")
        self.assertIsInstance(left.jobs[0], Job)
        pair.cache_clear()
        self.assertEqual(left, pair(10301, "approval"))
        self.assertNotEqual(left.jobs[0].area, pair(10453, "approval").jobs[0].area)
