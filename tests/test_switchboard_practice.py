import unittest
from pathlib import Path

from iraa.switchboard.core import solutions
from iraa.switchboard.independent import alternate
from iraa.switchboard.pencil import pencil
from iraa.switchboard.practice import AFTERNOON, FORMAT, MORNING, ORDERS, TRIPS, render, replay


class SwitchboardPractice(unittest.TestCase):
    def test_download_and_worksheet(self):
        self.assertEqual(render().encode(), Path("examples/switchboard.html").read_bytes())
        sheet = Path("docs/SWITCHBOARD.md").read_text()
        for row, data in zip(("N1", "N2", "S1", "S2"), MORNING, strict=True):
            self.assertIn("| " + row + " | " + " | ".join(data) + " |", sheet)
        self.assertEqual(AFTERNOON, ("2" + MORNING[0][1:], *MORNING[1:]))
        self.assertEqual(MORNING[0][0], "1")

    def test_worksheet_witnesses_follow_the_actual_pairings(self):
        sheet = Path("docs/SWITCHBOARD.md").read_text()
        for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)):
            cells = [MORNING[r][c] for r in (i, i + 2) for c in (j, 3 - j)]
            bay = min(set("123") - set(cells))
            labels = f"N{i + 1}, S{i + 1} | E{j + 1}, W{2 - j}"
            self.assertIn(f"| {labels} | {', '.join(cells)} | {bay} |", sheet)
        for plan in ("12 12", "12 21", "21 12", "21 21"):
            p, q = plan.split()
            j = int(p[0]) - 1
            reports = [AFTERNOON[r][c] for r in (0, int(p[0]) + 1) for c in (j, int(q[j]) + 1)]
            self.assertEqual(set(reports), set("123"))
            labels = f"N1, S{p[0]} | E{j + 1}, W{q[j]}"
            self.assertIn(f"| {plan} | {labels} | {', '.join(reports)} |", sheet)

    def test_joint_search_matches_every_public_order(self):
        for grid, expected in [(MORNING, {((0, 1), (1, 0))}), (AFTERNOON, set())]:
            self.assertEqual(set(solutions(grid)), expected)
            self.assertEqual(set(alternate(grid)), expected)
            self.assertEqual(pencil(grid).answers, expected)
        counts = {"12 12": (4, 4), "12 21": (0, 1), "21 12": (1, 1), "21 21": (4, 3)}
        for order in ORDERS:
            with self.subTest(order=order):
                report = replay({"format": FORMAT, "morning": order, "afternoon": order})
                pair = [report[name] for name in TRIPS]
                if order in counts:
                    self.assertEqual(tuple(r["blocked"] for r in pair), counts[order])
                elif order == "EXTRA":
                    self.assertEqual([r["avoidable_charge"] for r in pair], [500, 0])
                else:
                    self.assertEqual([r["decision"] for r in pair], ["review", "review"])

    def test_unplayed_trip_and_non_menu_export(self):
        record = {"format": FORMAT, "morning": "12 21", "afternoon": None}
        self.assertIsNone(replay(record)["afternoon"])
        for bad in ("12 11", "21 21\n", ["EXTRA"], {}, False):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replay({**record, "morning": bad})
        for changed in ({"format": "other"}, {"seed": 2}):
            with self.assertRaises(ValueError):
                replay({**record, **changed})
        with self.assertRaises(ValueError):
            replay({"format": FORMAT, "morning": "12 21"})
