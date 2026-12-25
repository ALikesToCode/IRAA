"""Check card feasibility against omitted positions, the printed version and scoring margins."""

from __future__ import annotations

import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from iraa.restart.crosscheck import neighbors, read_rows, rebuild, replay, verify_order
from iraa.restart.design import Pair, draw
from iraa.restart.development import search
from iraa.restart.sheet import KEYS, Sheet
from iraa.restart.solve import edits, solve
from iraa.restart.study import design, verify
from iraa.restart.trial import Outcome, brief, evaluate, losses, parse


def explicit(sheet: Sheet, card: str) -> tuple[int, int, int]:
    def failures(presses: str) -> int:
        wrong = 0
        for start in range(20):
            mode = start
            for letter in presses:
                mode = sheet.columns[KEYS.index(letter)][mode]
            wrong += mode not in (0, 10)
        return wrong

    counts = [failures(card[:i] + card[i + 1 :]) for i in range(len(card))]
    return failures(card), sum(c > 0 for c in counts), sum(counts)


class RestartTests(unittest.TestCase):
    pair: Pair
    sheet: Sheet
    answer: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.pair = draw(0)
        cls.sheet = cls.pair.before
        cls.answer = "AAAAABBCCCCCAAAA"

    def test_card(self):
        self.assertEqual(parse("card a B\tc\nNo other line"), "ABC")
        self.assertEqual(evaluate(self.sheet, "CARD REVIEW"), Outcome("review"))
        for text in (
            "",
            "AB",
            "CARD",
            "CARD A\ncard A",
            "CARD:A\nCARD B",
            "CARD A-B",
            "CARD ABC1",
            "Card AB,",
        ):
            self.assertEqual(evaluate(self.sheet, text), Outcome("invalid"))

    def test_table(self):
        text = brief(self.sheet)
        self.assertLess(len(text.encode()), 4000)
        rows = read_rows(text)
        for j, button in enumerate(KEYS):
            self.assertEqual(tuple(row[button] for row in rows), self.sheet.columns[j])
        for bad in ("", text.replace("North", "South"), text.replace("  1   |", "  2   |")):
            with self.assertRaises(ValueError):
                read_rows(bad)
        with self.assertRaises(ValueError):
            Sheet(((0,) * 20,) * 3)
        with self.assertRaises(ValueError):
            Sheet(self.sheet.columns[:2])

    def test_one_cell_changes_every_working_card(self):
        first, second = self.pair.before, self.pair.after
        self.assertEqual(
            sum(
                a != b
                for left, right in zip(first.columns, second.columns, strict=True)
                for a, b in zip(left, right, strict=True)
            ),
            1,
        )
        left, right = rebuild(first), rebuild(second)
        self.assertEqual(left[0], self.answer)
        self.assertEqual((len(left), len(right)), (4, 6))
        for sheet, winners, others in [(first, left, right), (second, right, left)]:
            best = solve(sheet)
            assert best is not None
            self.assertEqual(best.length, 16)
            self.assertGreaterEqual(best.width, 450)
            for card in winners:
                self.assertEqual(explicit(sheet, card), (0, 0, 0))
                for other in others:
                    self.assertGreaterEqual(edits(card, other), 5)
                    self.assertNotEqual(explicit(sheet, other), (0, 0, 0))

    def test_misses_by_position_including_the_first_and_last(self):
        rng = Random(47)
        for n in (0, 1, 2, 7, 15, 16, 17, 32):
            for _ in range(4):
                word = "".join(rng.choices(KEYS, k=n))
                actual = explicit(self.sheet, word)
                self.assertEqual(losses(self.sheet, word), actual)
                self.assertEqual(replay(read_rows(brief(self.sheet)), word), actual)
        self.assertEqual(losses(self.sheet, "B" * 16), (20, 16, 320))

    def test_impact_and_distance(self):
        word = self.answer
        for card, expected in [
            (word, Outcome("pass", 16, 0, 0, 0, 0, True, False)),
            (word[:-1], Outcome("fragile", 15, 0, 3, 30, 0, True, False)),
            (word[:-2], Outcome("wrong", 14, 10, 14, 140, 0, True, False)),
            (word[:-3], Outcome("wrong", 13, 10, 13, 168, 0, False, True)),
            ("AAAAACBCCA", Outcome("fragile", 10, 0, 10, 85, 0, False, True)),
            ("AAA" + word, Outcome("over", 19, 0, 0, 0, 3, False, False)),
            ("AAAA" + word, Outcome("over", 20, 0, 0, 0, 4, False, True)),
        ]:
            self.assertEqual(evaluate(self.sheet, "CARD " + card), expected)
            verify_order(self.sheet, card, expected)
        with self.assertRaises(ValueError):
            verify_order(self.sheet, word, replace(evaluate(self.sheet, "CARD " + word), material=True))

    def test_alignment(self):
        word = self.answer
        singles = neighbors(word)
        for card in [word, word[:-1], word[:-2], word[1:] + "A", word[2:] + "BB", "B" * 16]:
            self.assertEqual(edits(card, word) <= 2, not neighbors(card).isdisjoint(singles))

    def test_simpler_search(self):
        self.assertEqual(search(self.sheet, 1), "REVIEW")
        self.assertEqual(search(self.sheet, 4), self.answer)
        self.assertEqual(search(self.sheet, None, True), "AAAAACBCCA")

    def test_bad_start_or_digest(self):
        with self.assertRaises(ValueError):
            design((0, 1, 2, 3, True))
        with self.assertRaises(ValueError):
            design((0, 1, 2, 3, 3))
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "manifest.json"
            manifest.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                verify(Path(folder), sha256(b"other").hexdigest())
