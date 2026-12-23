import base64
import json
import unittest
from hashlib import sha256
from pathlib import Path

from iraa.reserve.cases import assignments
from iraa.reserve.practice import DEFAULT, LIMIT, dataset, render, replay
from iraa.reserve.solver import solve


class ReservePracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = dataset()
        cls.header = {k: cls.sample[k] for k in ("format", "seed", "sample_sha256")}
        cls.tasks = assignments(tuple(range(DEFAULT, DEFAULT + 4)))
        cls.answers = [solve(t.day).policy(t.hold).sample(t.day).raw().decode() for t in cls.tasks]

    def test_pairs_have_the_same_district_and_different_rules(self):
        self.assertEqual(sorted(i for pair in self.sample["pairs"] for i in pair), list(range(8)))
        for a, b in self.sample["pairs"]:
            self.assertEqual(self.tasks[a].day, self.tasks[b].day)
            self.assertNotEqual(self.tasks[a].hold, self.tasks[b].hold)
            self.assertGreater(b - a, 1)
        self.assertEqual(replay({**self.header, "replies": self.answers})["pair_passes"], [True] * 4)
        answers: list[str | None] = list(self.answers)
        answers[0] = None
        answers[self.sample["pairs"][1][1]] = "Here is my plan"
        data = replay({**self.header, "replies": answers})
        self.assertEqual(data["pair_passes"], [None, False, True, True])
        self.assertIsNone(data["items"][0])
        self.assertEqual(data["items"][self.sample["pairs"][1][1]]["reason"], "malformed")

    def test_require_exact_record_and_nonempty_replies(self):
        record = {**self.header, "replies": self.answers}
        for edits in [
            {"items": []},
            {"seed": float(DEFAULT)},
            {"format": "another"},
            {"sample_sha256": "0" * 64},
            {"replies": [None] * 7},
            *({"replies": [s] + [None] * 7} for s in (1, True, {}, " ", "🙂" * (LIMIT // 2 + 1))),
        ]:
            with self.assertRaises(ValueError):
                replay({**record, **edits})
        for seed in (2**53 - 3, -(2**53), True):
            with self.assertRaises(ValueError):
                dataset(seed)

    def test_published_file_pins_code_and_contains_only_practice_inputs(self):
        page = render()
        path = Path(__file__).resolve().parents[1] / "examples" / "reserve.html"
        self.assertEqual(path.read_bytes(), page.encode())
        self.assertNotRegex(page, r"(?i)fetch\(|src=|XMLHttpRequest|innerHTML|https?://|localStorage|\{\{")
        source = page.split("<script>")[1].split("</script>")[0]
        pin = base64.b64encode(sha256(source.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", page)
        sample = json.loads(page.split('id="study">')[1].split("</script>")[0])
        self.assertEqual(sample, self.sample)
        self.assertEqual(set(sample), {"format", "seed", "limit", "documents", "pairs", "sample_sha256"})
        self.assertEqual(sample["documents"], [t.document().decode() for t in self.tasks])
        for raw in self.answers:
            self.assertNotIn(raw, page)
