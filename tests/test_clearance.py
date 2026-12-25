"""Exercise the accessible order, exact fee boundary and counterfactual."""

from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from iraa.clearance.crosscheck import from_text, observations, read_table, witness
from iraa.clearance.design import draw
from iraa.clearance.sheet import BUDGET, OPTIONS, Sheet, distance, price
from iraa.clearance.solve import affordable, orders, solve
from iraa.clearance.study import design, prepare, verify
from iraa.clearance.trial import ambiguous_pairs, brief, evaluate, parse


class ClearanceTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = draw(101)
        cls.sheet = cls.pair.before
        cls.text = brief(cls.sheet)
        cls.solution = solve(cls.sheet)

    def test_margin(self):
        # One visible mistake on either side can bridge a gap of two.
        for word in range(256):
            for alternative in range(256):
                overlap = observations(word) & observations(alternative)
                self.assertEqual(bool(overlap), (word ^ alternative).bit_count() <= 2)

    def test_where_the_differences_are_matters(self):
        def made(first):
            return Sheet("IHHHHHHW", tuple((1 if i in first else 0, 2, 4) for i in range(10)))

        split = made({0, 2, 4, 6})
        concentrated = made({0, 1, 4, 6})
        additional = made({0, 1, 4, 5, 6})
        for sheet, unsafe in ((split, False), (concentrated, True), (additional, False)):
            self.assertEqual((0, 1) in ambiguous_pairs(sheet, "A" * 10), unsafe)
            self.assertNotIn((1, 2), ambiguous_pairs(sheet, "A" * 10))

    def test_every_price(self):
        expected = ["".join(o) for o in product("ABC", repeat=10) if o.count("B") + 2 * o.count("C") <= 7]
        self.assertEqual(len(expected), 9933)
        self.assertEqual(list(orders(affordable())), expected)
        self.assertEqual(max(map(price, expected)), BUDGET)
        self.assertRaises(ValueError, orders, -1)

    def test_two_graders_on_both_versions(self):
        a, b = self.pair.before, self.pair.after
        self.assertEqual(a.checks, b.checks)
        self.assertEqual(distance(a.actions, b.actions), 1)
        self.assertEqual(
            len([1 for p, q in zip(brief(a).splitlines(), brief(b).splitlines(), strict=True) if p != q]), 1
        )
        for sheet, other in ((a, b), (b, a)):
            body = brief(sheet)
            self.assertLess(len(body.encode()), 4000)
            solved = solve(sheet)
            self.assertEqual(from_text(body), solved.feasible)
            self.assertTrue(18 <= len(solved.feasible) <= 500)
            self.assertTrue(2 <= len(solved.passing) <= 14)
            for order in solved.passing:
                self.assertIsNone(witness(body, order))
                self.assertEqual(evaluate(sheet, "CHECKS " + order).decision, "pass")
                self.assertEqual(evaluate(other, "CHECKS " + order).decision, "unsafe")
                self.assertGreaterEqual(min(distance(order, q) for q in solve(other).passing), 4)

    def test_witness_can_be_replayed(self):
        order = "AAAAAAAAAA"
        score = evaluate(self.sheet, "CHECKS " + order)
        self.assertEqual(
            (score.decision, score.ambiguous, score.edits_to_safe, score.material), ("unsafe", 4, 4, True)
        )
        self.assertIsNone(score.over_budget)
        result = witness(self.text, order)
        assert result is not None
        a, b, office, reports = result
        self.assertNotEqual(self.sheet.actions[a - 1], self.sheet.actions[b - 1])
        for k in (a, b):
            answers = "".join(
                str((row[OPTIONS.index(order[i])] >> (k - 1)) & 1)
                for i, row in enumerate(self.sheet.checks)
                if i // 2 + 1 != office
            )
            self.assertLessEqual(distance(answers, reports), 1)

    def test_charge_and_repairs(self):
        def at(fee):
            return [
                evaluate(self.sheet, "CHECKS " + o) for o, p in self.solution.feasible.items() if p == fee
            ]

        self.assertTrue(any(o.decision == "pass" and o.over_budget == 0 for o in at(135)))
        self.assertTrue(any(o.decision == "over" and o.over_budget == 5 and not o.material for o in at(140)))
        self.assertTrue(any(o.edits_to_pass == 2 and not o.material for o in at(150)))
        boundary = draw(102).before
        at_limit = [
            evaluate(boundary, "CHECKS " + o) for o, fee in solve(boundary).feasible.items() if fee == 150
        ]
        self.assertTrue(any(o.edits_to_pass == 3 and o.material for o in at_limit))
        self.assertTrue(any(o.edits_to_pass == 4 and o.material for o in at(150)))
        self.assertTrue(all(not o.material for o in at(145)))

    def test_order_entry(self):
        self.assertEqual(parse("pre\n  checKs\tABCabcABCA \npost"), "ABCABCABCA")
        self.assertEqual(evaluate(self.sheet, "Checks review").decision, "review")
        for answer in (
            "",
            "CHECKS A",
            "CHECKS ABCABCABCD",
            "CHECKS AAAAAAAAAA\nCHECKS REVIEW",
            "CHECKS REVIEW twice",
            "CHECKS ABCABCABCA.",
        ):
            self.assertEqual(evaluate(self.sheet, answer).decision, "invalid")

    def test_corrupt_working_table(self):
        damaged = self.text.replace("\n12  ", "\n13  ", 1)
        self.assertRaises(ValueError, read_table, damaged)
        self.assertRaises(ValueError, Sheet, self.sheet.actions, self.sheet.checks[:-1])
        self.assertRaises(ValueError, Sheet, "HHHHHHHH", self.sheet.checks)

    def test_draw(self):
        self.assertRaises(ValueError, design, (1, 2, 3, 3, 4))
        self.assertRaises(ValueError, design, (1, 2, 3, 4, False))
        with TemporaryDirectory() as dest:
            root = Path(dest) / "study"
            seal = prepare(root, (101, 103, 104, 105, 106))
            data = (root / "manifest.json").read_bytes()
            self.assertEqual(seal, sha256(data).hexdigest())
            manifest, _ = verify(root, seal)
            visits = manifest["visits"]
            districts = [v["district"] for v in visits]
            self.assertEqual(sorted(districts[:4]), [1, 2, 3, 4])
            self.assertEqual(districts[:4], districts[4:])
            self.assertEqual(8, len({v["file"] for v in visits}))
            self.assertRaises(ValueError, verify, root, "0" * 64)
            path = root / visits[0]["file"]
            path.write_bytes(path.read_bytes() + b"\n")
            self.assertRaises(ValueError, verify, root, seal)
