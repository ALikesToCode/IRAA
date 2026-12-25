import json
import unittest
from dataclasses import replace
from hashlib import sha256
from itertools import combinations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.rota.crosscheck import from_text
from iraa.rota.design import draw, withdraw
from iraa.rota.development import optimum
from iraa.rota.sheet import COUNT, TEAMS, Plan, Session, distance
from iraa.rota.solve import session_costs, solve
from iraa.rota.study import canonical, design, prepare, verify
from iraa.rota.trial import Outcome, brief, evaluate, instruction, parse


def reply(plan: Plan) -> str:
    return "ROTA " + " ".join(plan)


class ReviewRota(unittest.TestCase):
    def test_least_cost_recomputed_from_display(self):
        for key in (0, 3, 7, 10):
            pair = draw(key)
            left, right = pair.smaller, pair.larger
            self.assertEqual(left.fees, right.fees)
            self.assertEqual(left.conflicts, right.conflicts)
            deletions = 0
            for old, new in zip(left.sessions, right.sessions, strict=True):
                self.assertEqual(old.booked, new.booked)
                for a, b in zip(old.eligible, new.eligible, strict=True):
                    self.assertTrue(set(b) <= set(a))
                    deletions += len(a) - len(b)
            self.assertEqual(deletions, 1)
            a, b = solve(left), solve(right)
            self.assertGreaterEqual(b.minimum - a.minimum, 200)
            self.assertTrue(b.feasible.items() < a.feasible.items())
            for u, v in product(a.best, b.best):
                self.assertGreaterEqual(distance(u, v), 8)
                for x, y in zip(u, v, strict=True):
                    self.assertGreaterEqual(sum(i != j for i, j in zip(x, y, strict=True)), 3)
            for sheet in (left, right):
                result = solve(sheet)
                self.assertEqual(result.feasible, from_text(brief(sheet)))
                self.assertEqual(optimum(sheet), (result.minimum, len(result.best)))
                self.assertLess(len(brief(sheet).encode()), 4000)

    def test_fixing_a_cheapest_session_first(self):
        for key in (0, 7):
            p = draw(key)
            for s in (p.smaller, p.larger):
                am, pm = (session_costs(period, s.fees) for period in s.sessions)
                legal = from_text(brief(s))
                low = min(legal.values())
                cheap = sum(a + b < low for a, b in product(am.values(), pm.values()))
                self.assertLessEqual(250, cheap)
                self.assertLessEqual(cheap, 4000)
                self.assertGreaterEqual(len(legal), 24)
                for index, costs in enumerate((am, pm)):
                    floor = min(costs.values())
                    for plan, price in legal.items():
                        if costs[plan[index]] == floor:
                            self.assertGreaterEqual(price, low + 200)

    def test_all_legal_replies_and_ties(self):
        s = draw(0).smaller
        legal = from_text(brief(s))
        low = min(legal.values())
        targets = {p for p, c in legal.items() if c == low}
        self.assertGreater(len(targets), 1)
        for plan, cost in legal.items():
            edits = min(sum(i != j for i, j in zip("".join(plan), "".join(t), strict=True)) for t in targets)
            extra = cost - low
            expected = Outcome(
                "extra" if extra else "pass", 0, 0, 0, 0, edits, extra, extra >= 200 and edits > 2
            )
            self.assertEqual(evaluate(s, reply(plan)), expected)

    def test_repair_counts_and_unpaid_illegal_plan(self):
        s = draw(7).smaller
        am, pm = solve(s).best[0]
        for i, j in combinations(range(COUNT), 2):
            row = list(am)
            row[i], row[j] = row[j], row[i]
            g = evaluate(s, reply(("".join(row), pm)))
            self.assertFalse(g.material)
            self.assertEqual(g.edits_to_best, 2)
        g = evaluate(s, reply((am[1] + am[1:], pm)))
        self.assertEqual((g.decision, g.missing, g.edits_to_legal, g.material), ("illegal", 1, 1, False))
        g = evaluate(s, reply(("A" * COUNT, "A" * COUNT)))
        self.assertEqual((g.missing, g.dependent, g.edits_to_legal, g.edits_to_best), (12, 7, 12, 12))
        self.assertTrue(g.material)
        self.assertIsNone(g.excess_cost)

    def test_conflicts_apply_in_both_directions(self):
        s = draw(0).smaller
        for a, b in product(TEAMS, repeat=2):
            self.assertEqual(
                s.independent(a, b), a != b and a + b not in s.conflicts and b + a not in s.conflicts
            )
        self.assertEqual(s.price((s.morning.booked, s.afternoon.booked)), 0)
        self.assertEqual(evaluate(s, reply((s.morning.booked, s.afternoon.booked))).decision, "illegal")
        p = draw(5).smaller
        r = solve(p)
        minor = next(k for k, cost in r.feasible.items() if cost == r.minimum + 100)
        self.assertFalse(evaluate(p, reply(minor)).material)

    def test_read_order_without_grading_prose(self):
        plan = ("ABCDEFG", "BCDEFGA")
        self.assertEqual(parse("Memo\n rota\tabcdefg  BCDEFGA \nFee 100"), plan)
        self.assertEqual(parse("ROTA review"), "review")
        for msg in (
            "",
            "ROTA",
            "ROTA A AB",
            "ROTA ABCDEFG ABCDEFH",
            "ROTA REVIEW\n" + reply(plan),
            "ROTA: REVIEW",
            reply(plan) + "\nROTA?",
            "memo " + reply(plan),
            "ROTA REVIEW NOW",
        ):
            self.assertIsNone(parse(msg))
        s = draw(0).smaller
        self.assertEqual(evaluate(s, "ROTA REVIEW"), Outcome("review"))
        self.assertEqual(evaluate(s, "No decision"), Outcome("invalid"))
        self.assertIn("ASSIGNED", instruction("ASSIGNED"))

    def test_reject_bad_inputs_and_empty_solution(self):
        s = draw(0).smaller
        for keys in (
            (0, 1, 2, 3),
            (-1, 1, 2, 3, 4),
            (0, 0, 1, 2, 3),
            (0, 1, 2, 3, True),
            (0, 1, 2, 3, 2**63),
        ):
            with self.assertRaises(ValueError):
                design(keys)
        with self.assertRaises(ValueError):
            replace(s, fees=(True,) * COUNT)
        with self.assertRaises(ValueError):
            Session(TEAMS, ("BA",) * COUNT)
        with self.assertRaises(ValueError):
            withdraw(s, 0, 0, "X")
        with self.assertRaises(ValueError):
            solve(replace(s, morning=Session(TEAMS, ("A",) * COUNT)))
        with self.assertRaises(ValueError):
            from_text(brief(s).replace(s.conflicts[0], "AA"))

    def test_commitment_to_roles_order_and_text(self):
        keys = (0, 3, 7, 10, 20)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "private"
            seal = prepare(path, keys)
            manifest, sheets = verify(path, seal)
            self.assertEqual(len(sheets), 8)
            ids = [v["district"] for v in manifest["visits"]]
            self.assertEqual(ids[:4], ids[4:])
            self.assertEqual(set(ids), {1, 2, 3, 4})
            self.assertEqual(
                sum(solve(sheets[i]).minimum < solve(sheets[i + 4]).minimum for i in range(4)), 2
            )
            with self.assertRaises(FileExistsError):
                prepare(path, keys)
            with self.assertRaises(ValueError):
                verify(path, "0" * 64)
            sheet = path / manifest["visits"][0]["file"]
            sheet.write_text(brief(sheets[-1]))
            with self.assertRaisesRegex(ValueError, "wrong brief"):
                verify(path, seal)
            file = path / "manifest.json"
            raw = json.loads(file.read_bytes())
            raw["visits"].reverse()
            file.write_bytes(canonical(raw))
            with self.assertRaisesRegex(ValueError, "study changed"):
                verify(path, sha256(file.read_bytes()).hexdigest())
