import math
import re
import unittest
from dataclasses import replace
from datetime import date

from iraa.retrieval import ranking, records


class RetrievalRankingTest(unittest.TestCase):
    def test_fixture_keys_follow_visible_records_on_a_hundred_seeds(self):
        for p in records.pairs(tuple(range(100))):
            self.assertEqual(len(set(p.documents)), 8)
            self.assertEqual({p.targets[0], p.targets[1]}, set(p.eligible()))
            for query, target in zip(p.queries, p.targets, strict=True):
                self.assertTrue(query.startswith(p.office + " | "))
                doc = p.documents[target].split(" | ")[1]
                nums = re.findall(r"\d+", doc)
                if p.family == "case-number":
                    self.assertIn(f"P-{nums[0]}.", query)
                if p.family == "date":
                    d = date.fromisoformat(doc.split()[3].removesuffix("."))
                    self.assertIn(f"{d.day} {records.MONTHS[d.month - 1]} {d.year}", query)
                if p.family == "permission":
                    self.assertEqual("without" in query, "not granted" in doc)
                if p.family == "direction":
                    self.assertEqual(
                        query.split("leaving ")[1].replace(" for ", " to "), doc.split("from ")[1]
                    )
                if p.family == "amount":
                    amounts = [int(re.findall(r"\d+", p.documents[i])[0]) for i in p.eligible()]
                    self.assertEqual(int(nums[0]), min(amounts) if "smaller" in query else max(amounts))
                if p.family == "paraphrase":
                    self.assertEqual("refund" in query, "money back" in doc)
                if p.family == "hindi":
                    self.assertEqual("स्थान" in query, "venue" in doc)
                if p.family == "shift":
                    hour = int(query.split()[-1][:2])
                    self.assertLessEqual(int(nums[0]), hour)
                    self.assertLess(hour, int(nums[2]))

    def test_default_balance_and_public_baseline(self):
        items = records.pairs(records.SEEDS)
        self.assertEqual(len({q for p in items for q in p.queries}), 192)
        self.assertEqual(len({tuple(sorted(p.documents)) for p in items}), 96)
        for family in records.FAMILIES:
            self.assertEqual({p.office for p in items if p.family == family}, set(records.OFFICES))
        stats = ranking.controls(items)
        self.assertEqual(stats["families"]["case-number"]["pair_hits"], 12)
        self.assertEqual(stats["families"]["direction"]["pair_hits"], 0)
        self.assertEqual(stats["all"]["pairs"], 96)
        self.assertEqual(stats["all"]["pair_hits"], 12)
        self.assertEqual(ranking.words("École 2, कार्यक्रम"), ["école", "2", "कार्यक्रम"])
        with self.assertRaises(ValueError):
            ranking.controls([replace(items[0], targets=(3, 3))])
        for seeds in ((), (1, 1), (True,), (-1,)):
            with self.assertRaises(ValueError):
                records.pairs(seeds)

    def test_rank_ties_and_visible_office_filter(self):
        pair = records.build("permission", 1)
        a, b = pair.targets
        other = next(i for i in range(8) if i not in (a, b))
        scores = [[0.0] * 8, [0.0] * 8]
        scores[0][a] = 1.0
        scores[0][b] = 1 - 1e-12
        scores[1][other], scores[1][b] = 1.0, 0.75
        trial = ranking.grade(pair, scores)
        self.assertEqual(trial.ranks, (2, 2))
        self.assertEqual(trial.filtered, (2, 1))
        self.assertEqual((trial.ties_at_first, trial.wrong_office), (1, 1))
        totals = ranking.summarize([trial])["all"]
        self.assertEqual(totals["mean_reciprocal_rank"], 0.5)
        self.assertEqual((totals["top_1"], totals["top_3"], totals["pair_hits"]), (0, 2, 0))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            ranking.summarize([trial, trial])

    def test_cosine_rejects_invalid_vectors_and_normalizes(self):
        pair = records.build("date", 2)
        vectors = [[0, -1]] * 8 + [[2, 0], [0, 17]]
        vectors[pair.targets[0]] = [23, 0]
        vectors[pair.targets[1]] = [0, 42]
        scores = ranking.cosine(pair, vectors)
        self.assertEqual(ranking.grade(pair, scores).ranks, (1, 1))
        for bad in (None, [], [1], [0, 0], [math.nan, 0], [math.inf, 0], [False, 0], [10**400, 0]):
            with self.assertRaises(ValueError):
                ranking.cosine(pair, [bad, *vectors[1:]])
        with self.assertRaises(ValueError):
            ranking.cosine(pair, vectors[:-1])
        with self.assertRaises(ValueError):
            ranking.grade(pair, [[math.inf] * 8] * 2)
