from __future__ import annotations

from collections import Counter
from dataclasses import replace
from itertools import combinations_with_replacement, product
from unittest import TestCase

from iraa.attendance import Archive, Notice, bounds, replay, resolve
from iraa.attendance_audit import _edit, _read, audit, independent
from iraa.attendance_cases import CONTRASTS, SEEDS, WIDTHS, contrast


def enumerate_counts(population: int, totals: dict[str, int]) -> Counter[int]:
    tokens = ("", "A", "B", "C", "AB", "AC", "BC", "ABC")
    histogram = Counter()
    for team in combinations_with_replacement(tokens, population):
        if all(sum(set(k) <= set(person) for person in team) == n for k, n in totals.items()):
            histogram[sum(len(person) >= 2 for person in team)] += 1
    return histogram


class WorkshopCounts(TestCase):
    def test_unordered_teams_match_both_solvers_including_impossible_totals(self):
        for a, b, c, ab in product(range(3), repeat=4):
            totals = {"A": a, "B": b, "C": c, "AB": ab}
            expected = enumerate_counts(3, totals)
            self.assertEqual(independent("ABC", 3, totals), expected)
            actual = bounds(3, "ABC", totals)
            if not expected:
                self.assertIsNone(actual)
                continue
            assert actual is not None
            self.assertEqual(
                (actual.low, actual.high, actual.rosters),
                (min(expected), max(expected), sum(expected.values())),
            )

    def test_one_more_repeat_attendee_changes_the_claim(self):
        actual = bounds(4, "ABC", {"A": 2, "B": 2, "C": 2, "AB": 1})
        assert actual is not None
        self.assertEqual(actual.interval(), "1-3")
        self.assertEqual([actual.verdict(t) for t in (1, 2, 3, 4)], ["yes", "open", "open", "no"])

    def test_whole_sample_independent_counts_and_single_edits(self):
        summary = audit()
        self.assertEqual(summary["edits"], {"issued": 3, "count": 3, "edition": 3, "source": 3})
        self.assertEqual(summary["widths"]["4"]["fitting"], [2, 22])
        self.assertEqual(summary["widths"]["5"]["fitting"], [2, 41])
        for seed, width, kind in product(SEEDS, WIDTHS, range(3)):
            draw, a, b = contrast(seed, width, kind)
            self.assertEqual((a.verdict, b.verdict), CONTRASTS[kind])
            self.assertGreater(draw, 0)
            self.assertEqual(a.archive.threshold, b.archive.threshold)
            self.assertEqual(_edit(a.archive, b.archive), _edit(b.archive, a.archive))
            with self.assertRaises(ValueError):
                _edit(a.archive, replace(b.archive, cutoff=b.archive.cutoff - 1))

    def test_unpinned_sample_and_unknown_contrast(self):
        _, a, b = contrast(31, 4, 1)
        self.assertEqual((a.verdict, b.verdict), CONTRASTS[1])
        for width, kind in ((3, 0), (4, -1), (4, 3)):
            with self.assertRaises(ValueError):
                contrast(31, width, kind)


class WorkshopNotices(TestCase):
    def setUp(self):
        self.archive = Archive(
            "ABC",
            4,
            2,
            7,
            18,
            ("A", "B", "C", "AB", "BC"),
            (
                Notice(11, 7, 6, "office", "C", 2),
                Notice(12, 7, 8, "office", "B", 2),
                Notice(13, 7, 11, "office", "AB", 1),
                Notice(14, 7, 15, "office", "BC", "-"),
                Notice(15, 7, 4, "office", "BC", 0),
                Notice(16, 7, 18, "office", "A", 2),
                Notice(17, 7, 12, "office", "A", 3),
                Notice(18, 7, 19, "office", "A", 1),
                Notice(19, 6, 17, "office", "AB", 2),
                Notice(20, 7, 18, "blog", "C", 4),
            ),
        )

    def test_inclusive_cutoff_and_retracted_is_unknown(self):
        counts = resolve(self.archive)
        self.assertEqual(counts, _read(self.archive.facts()))
        self.assertEqual(counts, resolve(replace(self.archive, notices=self.archive.notices[::-1])))
        self.assertEqual(counts.sources, "16,12,11,13,14")
        self.assertEqual(counts.counts, {"A": 2, "B": 2, "C": 2, "AB": 1})
        earlier = replace(self.archive, cutoff=14)
        self.assertEqual(resolve(earlier).counts["BC"], 0)
        with self.assertRaisesRegex(ValueError, "tied"):
            _read(replace(self.archive, notices=self.archive.notices * 2).facts())

    def test_count_people_once_and_include_three_way_overlaps(self):
        evidence = resolve(self.archive)
        for roster, value in (
            ("ABC A B C", 1),
            (" A   C  B CBA ", 1),
            ("- AB AC BC", 3),
            ("AA B B C", "workshop"),
            ("A B C D", "workshop"),
            ("- - - -", "counts"),
            ("- ABC A", "population"),
            ("A BC B AC", "counts"),
            ("", "missing"),
        ):
            self.assertEqual(replay(self.archive, evidence, roster), value)
