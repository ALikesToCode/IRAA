from __future__ import annotations

import json
import unittest
from itertools import permutations

from iraa.domain import encode
from iraa.stockroom.cases import pair, priority_order
from iraa.stockroom.checks import independent
from iraa.stockroom.desk import DESKS, Board, Job, Rules, check, outcomes, subsets, ways, word


class TestStockroom(unittest.TestCase):
    def test_skips_consume_a_row_and_never_partially_transfer(self):
        board = Board((1, 1, 0, 0), (2, 2, 2, 2), ((0, 1, 2), (1, 0, 1), (0, 1, 2)))
        self.assertEqual(board.trace("ABC"), [(1, 1, 0, 0), (1, 1, 0, 0), (2, 0, 0, 0), (0, 2, 0, 0)])
        job = Job(board, (0, 2, 0, 0), ((0, 1), (1, 2), (1, 0)), 2, "ab")
        self.assertEqual(check(job, "ba").orders, 1)
        self.assertTrue(check(job, "ab").safe)
        self.assertFalse(job.counterexample("CAB"))
        self.assertFalse(job.counterexample("ABC"))
        self.assertFalse(check(job, "ac").safe)
        self.assertEqual(check(job, "ac").orders, 0)
        full = Board((2, 1, 0, 0), (2, 2, 2, 2), board.transfers)
        self.assertEqual(full.trace("ABC")[1], full.opening)
        for bad in ["", "AAB", "AAAB", "BAC ", "AaC", "ΑBC"]:
            with self.assertRaises(ValueError):
                board.trace(bad)
        for bad in ["aa", "abc", "aC", "d", "-", "a "]:
            with self.assertRaises(ValueError):
                check(job, bad)

    def test_rank_and_all_eligibility_masks(self):
        width = 2
        words = sorted({"".join(p) for p in permutations("AABBCC")})
        self.assertEqual([word(width, i) for i in range(ways((2, 2, 2)))], words)
        with self.assertRaises(ValueError):
            word(width, len(words))
        board = Board((0,) * 4, (2,) * 4, ((0, 1, 1),) * 6)
        for i in range(6):
            for j in range(6):
                if i // 2 == j // 2:
                    continue
                r = Rules.compile(width, ((i, j),))
                expected = sum(
                    1 << k for k, w in enumerate(words) if board.rows(w).index(i) < board.rows(w).index(j)
                )
                self.assertEqual(r.allowed("a"), expected)
                self.assertEqual(r.allowed(""), (1 << len(words)) - 1)

    def test_changed_capacity_and_distinct_repairs(self):
        pair1 = pair(13201, "branch", 1)
        self.assertEqual(pair1.draw, 633)
        self.assertEqual(pair1, pair(13201, "branch", 1, draw=633))
        a, b = pair1.sound, pair1.faulty
        self.assertEqual(a.proposed, "fgj")
        self.assertTrue(check(a, "fgj").safe)
        self.assertEqual(check(b, "fgj").orders, 128)
        self.assertEqual(check(b, "fgj").failures.bit_count(), 6)
        self.assertTrue(b.counterexample("ACCCABBAB"))
        self.assertEqual(b.board.trace("ACCCABBAB")[-1], (3, 0, 0, 0))
        self.assertEqual(a.board.trace("ACCCABBAB")[-1], a.target)
        self.assertEqual([g for g in subsets(13, 3) if check(b, g).safe], ["hjm", "jkm"])
        self.assertEqual(check(b, "mjh").orders, 12)
        self.assertEqual(check(b, "jkm").orders, 6)
        self.assertFalse(b.counterexample("AAABBBCCC"))

    def test_every_order_and_every_affordable_replacement(self):
        for size, delta, draw in [("branch", 1, 633), ("depot", -1, 1172)]:
            p = pair(13201, size, delta, draw=draw)
            a, b = p.sound, p.faulty
            self.assertEqual(sum(b.board.capacity) - sum(a.board.capacity), delta)
            self.assertEqual([k for k, v in a.public().items() if b.public()[k] != v], ["capacity"])
            for order in permutations(DESKS):
                self.assertFalse(b.counterexample(priority_order(b, order)))
            for job in (a, b):
                audit = independent(json.loads(encode(job.public())))
                self.assertEqual(audit.endings, outcomes(job.board))
                options = subsets(len(job.gates), job.limit)
                self.assertEqual(set(audit.choices), set(options))
                for keys in options:
                    result = check(job, keys)
                    self.assertEqual((result.orders, result.failures.bit_count()), audit.choices[keys])
                for order in audit.examples:
                    self.assertTrue(job.counterexample(order))
                current = check(job, job.proposed)
                self.assertEqual(current.example(job.board.width), next(iter(audit.examples), None))
                self.assertEqual(current.safe, job == a)

    def test_bad_draw_or_request(self):
        for bad in [0, 10001, True, 1]:
            with self.assertRaises(ValueError):
                pair(13201, "branch", 1, draw=bad)
        for bad in [("town", 1), ("branch", 0), ("branch", True)]:
            with self.assertRaises(ValueError):
                pair(13201, *bad)
