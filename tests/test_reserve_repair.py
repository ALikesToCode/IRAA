import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from itertools import combinations, product
from pathlib import Path

from iraa.domain import digest, encode
from iraa.reserve.audit import Dispatcher
from iraa.reserve.cases import assignments
from iraa.reserve.desk import District, Plan
from iraa.reserve.packets import prepare
from iraa.reserve.repair import _inspect, additions, diagnose, main
from iraa.reserve.results import report
from iraa.reserve.solver import solve


def rosters(teachers):
    for k in range(1, len(teachers) + 1):
        for group in combinations(teachers, k):
            yield "".join(group)


def supports(actions, openings):
    return all(t in opts for t, opts in zip(actions, openings, strict=True))


class PriceTests(unittest.TestCase):
    def test_instructions_alone_or_more_teachers_or_neither(self):
        day = District((2, 3, 7), ("ABC", "A", "B"), 2)
        # Sending C to school a keeps both specialists available.
        self.assertEqual(
            additions(day, False, Plan("AB", "AAB")), {"revise": 7, "retain": None, "premium": 0}
        )
        self.assertEqual(
            additions(day, False, Plan("ABC", "AAB")), {"revise": 0, "retain": None, "premium": 0}
        )
        self.assertEqual(additions(day, True, Plan("ABC", "-AB")), {"revise": 0, "retain": 0, "premium": 7})
        day = District((2, 3, 7), ("AB", "AC"), 2)
        self.assertEqual(additions(day, False, Plan("A", "AA")), {"revise": 3, "retain": 10, "premium": 0})

    def test_prices_against_named_teachers_and_complete_opening_lists(self):
        day = District((4, 2, 3, 4), ("AB", "ABC", "BCD", "AD"), 3)
        for hold in (False, True):
            desk = Dispatcher(day.document(hold))
            options = {r: desk.openings(r) for r in rosters(day.teachers) if desk.ordered(r)}
            best = min(map(desk.price, options))
            for roster in rosters(day.teachers):
                choices = [
                    "".join(t for t in row if t in roster) + ("-" if hold else "") for row in day.eligible
                ]
                candidates = [r for r in options if set(roster) <= set(r)]
                revise = min(map(desk.price, candidates))
                for actions in product(*choices):
                    retain = min(
                        (
                            desk.price(r) - desk.price(roster)
                            for r in candidates
                            if supports(actions, options[r])
                        ),
                        default=None,
                    )
                    self.assertEqual(
                        additions(day, hold, Plan(roster, "".join(actions))),
                        {"revise": revise - desk.price(roster), "retain": retain, "premium": revise - best},
                    )
            desk.finish.cache_clear()

    def test_excludes_illegal_plans_and_impossible_districts(self):
        day = District((2, 3), ("A", "A"), 2)
        for plan in (Plan("A", "-A"), Plan("A", "AA"), Plan("AA", "AA"), Plan("B", "BB")):
            with self.assertRaises(ValueError):
                additions(day, False, plan)


class StudyRepairTests(unittest.TestCase):
    def test_only_complete_participants_and_legal_replies_get_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "case"
            seeds = (791, 792, 793, 794)
            seal = prepare(root, seeds, ("plain", "partial"), ("partial",))["manifest_sha256"]
            tasks = assignments(seeds)
            folder = root / "plain"
            for n, t in enumerate(tasks, 1):
                plan = solve(t.day).policy(t.hold).sample(t.day)
                (folder / f"answer-{n}.json").write_bytes(plan.raw() if n <= 2 else b"{}")
            (root / "partial" / "answer-1.json").write_bytes(b"{}")
            result = report(root, seal)
            evidence = diagnose(root, seal)
            self.assertEqual(evidence["results_sha256"], digest(result))
            self.assertEqual(
                evidence["settings"]["partial"], {"procedure": "missing", "assisted": True, "items": None}
            )
            row = evidence["settings"]["plain"]
            self.assertEqual(row["procedure"], "unrecorded")
            self.assertEqual(row["items"][2:], [None] * 6)
            for item in row["items"][:2]:
                self.assertGreater(item["orders"], 0)
                self.assertTrue(all(v == 0 for k, v in item.items() if k != "orders"))
            path = Path(tmp) / "evidence.json"
            path.write_text(encode(evidence) + "\n")
            output = io.StringIO()
            with redirect_stdout(output):
                main([str(root), "--expect", seal, "--check", str(path)])
            self.assertEqual(
                json.loads(output.getvalue()), {"verified": True, "report_sha256": digest(evidence)}
            )
            (folder / "answer-1.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "answers changed"):
                _inspect(root, "plain", tasks, seal, result["settings"]["plain"])
