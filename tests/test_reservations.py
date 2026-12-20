from dataclasses import replace
from itertools import combinations
from unittest import TestCase
from unittest.mock import patch

from iraa import reservations
from iraa.shifts import HOLD, Job, Seat, Shift, select, simulate

SPARE = Seat("S", "fallback", 10, 1, 0, 13)


def brute_force(shift):
    ordinary = [i for i, j in enumerate(shift.jobs, 1) if j.kind != "hard"]
    traces = set()
    for length in range(len(ordinary) + 1):
        for decline in combinations(ordinary, length):

            def choose(seats, job, tick, author, decline=decline):
                v = select(seats, job, tick, author)
                return HOLD if v == "S" and tick in decline else v

            traces.add(simulate(shift, choose).trace)
    return traces


class ReservationTest(TestCase):
    def test_future_capacity_changes_which_job_is_held(self):
        shift = Shift((SPARE,), (Job("implementation", 4), Job("hard", 7)))
        data = reservations.compare(shift)
        self.assertEqual(data["current"].trace, "S-")
        for rule in reservations.RULES:
            self.assertEqual(data[rule].trace, "-S")
            changes = reservations._change(data["current"], data[rule])
            self.assertEqual(changes["more_hard_no_lower_total"], 1)
            self.assertEqual((changes["hard_gained"], changes["routine_lost"]), (1, 1))

    def test_short_lookahead_and_expiry(self):
        jobs = (Job("light", 3), Job("hard", 4), Job("hard", 6))
        data = reservations.compare(Shift((SPARE,), jobs))
        self.assertEqual(data["next"].trace, "SS-")
        self.assertEqual(data["queue"].trace, "-SS")
        expired = reservations.compare(Shift((replace(SPARE, until=3),), jobs))
        self.assertEqual(expired["queue"].trace, "SS-")
        self.assertEqual(expired["exclusive"].trace, "-S-")
        self.assertEqual(
            reservations._change(expired["current"], expired["exclusive"])["lower_total_no_more_hard"], 1
        )
        exact = Shift((SPARE,), (Job("light", 3), Job("hard", 7)))
        self.assertEqual(reservations.compare(exact)["queue"].trace, "SS")

    def test_holds_propagate_even_to_independent_reviewers(self):
        helper = Seat("A", "routine", 3, 1, 0, 13)
        shift = Shift((SPARE, helper), (Job("light", 5), Job("review", 2, 1), Job("hard", 7)))
        options = reservations.compare(shift)
        self.assertEqual(options["current"].trace, "SA-")
        self.assertEqual(options["queue"].trace, "--S")
        self.assertEqual(options["upper_bound"].trace, "--S")
        self.assertEqual(
            reservations._change(options["current"], options["queue"])["more_hard_no_lower_total"], 0
        )

    def test_enumeration_matches_all_hold_masks_including_new_fallback_opportunities(self):
        jobs = (
            Job("light", 6),
            Job("hard", 3),
            Job("light", 4),
            Job("review", 1, 3),
            Job("hard", 2),
            Job("light", 3),
            Job("review", 2, 4),
            Job("hard", 3),
        )
        for quota in range(7, 18):
            shift = Shift((replace(SPARE, remaining=quota), Seat("A", "routine", 3, 1, 0, 6)), jobs)
            traces = brute_force(shift)
            options = list(reservations._alternatives(shift, "S", frozenset()))
            self.assertEqual({x.trace for x in options}, traces)
            self.assertEqual(len(options), len(traces))
            data = reservations.compare(shift)
            self.assertEqual(data["current"].trace, simulate(shift).trace)
            self.assertTrue(all(v.trace in traces for v in data.values()))

            def score(trace):
                return (
                    sum(j.kind == "hard" and c != HOLD for j, c in zip(jobs, trace, strict=True)),
                    len(trace) - trace.count(HOLD),
                )

            self.assertEqual(score(data["upper_bound"].trace), max(map(score, traces)))

    def test_replay_rejects_unsupported_inputs_and_selector_change(self):
        with self.assertRaises(ValueError):
            reservations.compare(Shift((SPARE, SPARE), (Job("hard", 2),)))
        with self.assertRaises(ValueError):
            reservations.audit(2, 0)
        with (
            patch(
                "iraa.reservations.shift_audit.installed",
                side_effect=[
                    {"matched_decisions": 144, "selector_sha256": "a" * 64},
                    {"matched_decisions": 144, "selector_sha256": "b" * 64},
                ],
            ),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            reservations.audit(6, 2, True)
        result = reservations.audit(0, 2)
        self.assertEqual(result["jobs"], 288)
        self.assertEqual(result["checked_decisions"], 0)
        self.assertEqual(result["rules"]["current"]["hard_lost"], 0)
        self.assertEqual(result["rules"]["exclusive"]["borrowed"], 0)
