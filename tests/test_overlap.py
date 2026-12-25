"""Exercise the workbook order with direct register enumeration and deliberately misleading counts."""

from __future__ import annotations

import re
import unittest
from itertools import combinations, combinations_with_replacement
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.overlap.design import blocks, draw, pooled
from iraa.overlap.proof import CERTIFICATES, check, tight_forms, upper
from iraa.overlap.sheet import DAYS, PAIRS, Sheet, need, report
from iraa.overlap.solve import solve
from iraa.overlap.study import design, prepare, verify
from iraa.overlap.trial import brief, evaluate, parse


def read_table(text: str) -> Sheet:
    tokens = dict(re.findall(r"\b([A-E]{1,2}) ([0-9]+)\b", text))
    size = int(text.split("same ")[1].split(" teachers")[0])
    return Sheet(
        size, tuple(int(tokens[d]) for d in DAYS), tuple(int(tokens[a + b]) for a, b in combinations(DAYS, 2))
    )


class Workbooks(unittest.TestCase):
    def test_registers(self):
        actual = {}
        for rows in combinations_with_replacement(range(32), 4):
            key = report(rows)
            value = sum(sum((v >> day) & 1 for day in range(5)) >= 3 for v in rows)
            if key not in actual:
                actual[key] = set()
            actual[key].add(value)
        self.assertTrue(any(len(counts) > 1 for counts in actual.values()))
        for sheet, counts in actual.items():
            result = solve(sheet)
            self.assertEqual((result.minimum, result.maximum), (min(counts), max(counts)))
            self.assertEqual(report(result.example), sheet)
            self.assertEqual(need(result.example), max(counts))

    def test_totals(self):
        exact = {}
        for counts in combinations_with_replacement(range(6), 8):
            key = (sum(counts), sum(v * (v - 1) // 2 for v in counts))
            exact[key] = max(exact.get(key, 0), sum(v >= 3 for v in counts))
        for (s, p), goal in exact.items():
            self.assertEqual(pooled(8, s, p), goal)

    def test_day_pairs_and_ties(self):
        self.assertEqual(len(CERTIFICATES), 125)
        self.assertEqual(len({tuple(sorted(c)) for c in CERTIFICATES}), 4)
        for n in (1, 3, 20):
            for flag in range(32):
                s = report((flag,) * n)
                result = solve(s)
                self.assertEqual(result.maximum, n if len([d for d in range(5) if flag >> d & 1]) >= 3 else 0)
                self.assertEqual(result.minimum, result.maximum)

    def test_two_proofs(self):
        p = draw(12, 18)
        for s in (p.smaller, p.larger):
            m, w = upper(s)
            witness = solve(s).example
            check(s, m, witness, w)
            with self.assertRaises(ValueError):
                check(s, m, (witness[0] ^ 1, *witness[1:]), w)
            with self.assertRaises(ValueError):
                check(s, m, witness, (0,) * 15)
            with self.assertRaises(ValueError):
                check(s, m, witness, tuple(x + 1 for x in w))
            with self.assertRaises(ValueError):
                check(s, m + 1, witness, w)

    def test_swaps(self):
        manifest, sheets = design((100, 101, 102, 103, 104))
        self.assertEqual(len(manifest["visits"]), 8)
        signed = []
        for i, a in enumerate(sheets[:4]):
            b = sheets[i + 4]
            self.assertEqual(a.daily, b.daily)
            self.assertEqual(sorted(a.both), sorted(b.both))
            self.assertEqual(sum(x != y for x, y in zip(a.both, b.both, strict=True)), 2)
            x, y = solve(a).maximum, solve(b).maximum
            self.assertGreaterEqual(abs(x - y), 2)
            signed.append(x < y)
            self.assertEqual(evaluate(b, f"KITS {x}").two_or_more, True)
            self.assertTrue(tight_forms(a, x).isdisjoint(tight_forms(b, y)))
            for s in (a, b):
                self.assertEqual(read_table(brief(s)), s)
                self.assertLess(len(brief(s).encode()), 4000)
                result = solve(s)
                self.assertGreaterEqual(result.groups, 12)
                self.assertGreaterEqual(result.maximum - result.minimum, 2)
                self.assertGreater(blocks(s), result.maximum)
                self.assertGreater(pooled(s.size, sum(s.daily), sum(s.both)), result.maximum)
                self.assertEqual(upper(s)[0], result.maximum)
                for (u, v), count in zip(PAIRS, s.both, strict=True):
                    self.assertGreater(count, max(0, s.daily[u] + s.daily[v] - s.size))
                    self.assertLess(count, min(s.daily[u], s.daily[v]))
        self.assertEqual(sum(signed), 2)

    def test_all_orders(self):
        s = draw(7, 18).smaller
        m = solve(s).maximum
        for n in range(s.size + 1):
            result = evaluate(s, f"notes\n KITS\t00{n} \nend")
            self.assertEqual(result.decision, "short" if n < m else "extra" if n > m else "pass")
            self.assertEqual(result.two_or_more, abs(m - n) >= 2)
            self.assertEqual(result.shortage, max(m - n, 0))
            self.assertEqual(result.excess_cost, max(n - m, 0) * 100)
        self.assertEqual(evaluate(s, "KITS REVIEW").decision, "review")
        self.assertEqual(parse("KITS " + "0" * 5000, 18), 0)
        for line in [
            "",
            "KITS",
            "KITS +3",
            "KITS 1.2",
            "KITS 19",
            "KITS 4 #",
            "KITS 3\nKITS 3",
            "KITS 4\nKITS a",
            "KITS \u0663",
            "KITS 7 8",
            "KITS " + "9" * 5000,
        ]:
            self.assertEqual(evaluate(s, line).decision, "invalid")

    def test_bad_counts(self):
        for flags in [(-1,), (True,), (32,), ()]:
            with self.assertRaises(ValueError):
                report(flags)
        with self.assertRaises(ValueError):
            Sheet(4, (2,) * 5, (0,) * 9)
        with self.assertRaises(ValueError):
            Sheet(4, (4,) * 5, (1,) * 10)
        with self.assertRaises(ValueError):
            solve(Sheet(4, (1,) * 5, (0,) * 10))
        with self.assertRaises(ValueError):
            draw(100, 16, limit=0)
        with self.assertRaises(ValueError):
            design((1, 1, 2, 3, 4))

    def test_private_digests(self):
        with TemporaryDirectory() as directory:
            p = Path(directory) / "trial"
            keys = (100, 101, 102, 103, 104)
            seal = prepare(p, keys)
            m, sheets = verify(p, seal)
            self.assertEqual(len(sheets), 8)
            with self.assertRaises(FileExistsError):
                prepare(p, keys)
            with self.assertRaises(ValueError):
                verify(p, "0" * 64)
            path = p / m["visits"][0]["file"]
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                verify(p, seal)
