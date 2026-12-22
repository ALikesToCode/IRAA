from __future__ import annotations

from dataclasses import replace
from itertools import permutations, product
from unittest import TestCase

from iraa.booking import Attempt, Record, apply, replay, solve
from iraa.booking_audit import audit, enumerate_orders
from iraa.booking_cases import CONTRASTS, DEPTHS, SEEDS, VERDICTS, Puzzle, contrast


def sample() -> Record:
    # Two desks try to give P the last X place. The third cancels Q's Y place.
    request = Attempt("P", "-", "X", "?")
    return Record((1, 1), "-Y---", "X----", ((request,), (request,), (Attempt("Q", "Y", "-", "1"),)), (0, 0))


class Bookings(TestCase):
    def test_condition_and_space_both_matter(self):
        move = Attempt("P", "X", "Y", "?")
        self.assertEqual(apply((1, 1), "XY---", move), "XY---")
        self.assertEqual(apply((1, 1), "-----", move), "-----")
        self.assertEqual(apply((1, 2), "XY---", move), "YY---")
        self.assertEqual(apply((1, 1), "X----", replace(move, after="-")), "-----")

    def test_both_outcomes_and_uniqueness(self):
        record = sample()
        for receipt, expected in (("?", (3, 3)), ("1", (0, 3)), ("0", (3, 0))):
            a, b, c = record.logs
            r = replace(record, logs=(a, (replace(b[0], receipt=receipt),), c))
            result = solve(r)
            self.assertEqual(tuple(v.count for v in result.values()), expected)
            self.assertEqual(enumerate_orders(r), {k: v.count for k, v in result.items()})
            outcomes = [replay(r, "".join(p)) for p in permutations("ABC")]
            for name, value in result.items():
                self.assertEqual(outcomes.count(name), value.count)
                if value.count:
                    self.assertEqual(replay(r, value.example), name)
                else:
                    self.assertEqual(value.example, "-")

    def test_order_and_endpoints(self):
        r = sample()
        for order, result in (
            ("CAB", "changed"),
            ("BCA", "unchanged"),
            ("ABA", "order"),
            ("A日C", "order"),
            ("abc", "order"),
            ("AB", "length"),
            ("ABCA", "length"),
        ):
            self.assertEqual(replay(r, order), result)
        bad = replace(r, end="-----")
        self.assertEqual(replay(bad, "ABC"), "end")
        self.assertFalse(any(v.count for v in solve(bad).values()))
        with self.assertRaises(ValueError):
            _ = Puzzle(bad, solve(bad)).verdict

    def test_bad_inputs(self):
        for kwargs in (
            {"capacity": (1, False)},
            {"start": "-XY"},
            {"end": "XXX--"},
            {"target": (-1, 1)},
            {"target": (2, 0)},
            {"logs": ((), (), ())},
        ):
            with self.assertRaises(ValueError):
                replace(sample(), **kwargs)
        for args in (("PQ", "X", "Y", "?"), ("P", "X", "X", "?"), ("T", "Z", "Y", "?"), ("T", "-", "Y", "f")):
            with self.assertRaises(ValueError):
                Attempt(*args)

    def test_all_published_pairs_have_one_remote_edit_and_the_right_counts(self):
        report = audit()["depths"]
        self.assertEqual([report[d]["possible_orders"] for d in ("4", "6")], [34650, 17153136])
        self.assertEqual([report[d]["valid_orders"] for d in ("4", "6")], [[2, 608], [340, 40529]])
        for seed, depth in product(SEEDS, DEPTHS):
            answers = []
            for kind in range(len(CONTRASTS)):
                _, a, b = contrast(seed, depth, kind)
                self.assertEqual((a.verdict, b.verdict), CONTRASTS[kind])
                answers.extend((a.verdict, b.verdict))
            self.assertCountEqual(answers, VERDICTS * 2)
        self.assertEqual(contrast(9901, 6, 2), contrast(9901, 6, 2, search=True))
        for args in ((9901, 4, -1), (9901, 5, 1)):
            with self.assertRaises(ValueError):
                contrast(*args)
