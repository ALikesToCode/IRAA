import base64
import io
import json
import re
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from iraa.domain import digest, encode
from iraa.priority.cases import assignments
from iraa.priority.mark import best
from iraa.priority.practice import DEFAULT, LIMIT, dataset, main, render, replay
from tests.test_priority_study import tiny


class PriorityPracticeTests(unittest.TestCase):
    @patch("iraa.priority.cases.pair", tiny)
    def test_first_replies_keep_their_pairs_and_missing_slots(self):
        sample = dataset()
        self.assertEqual(sorted(i for pair in sample["pairs"] for i in pair), list(range(8)))
        tasks = assignments(tuple(range(DEFAULT, DEFAULT + 4)))
        for i, j in sample["pairs"]:
            self.assertEqual(tasks[i].seed, tasks[j].seed)
            self.assertNotEqual(tasks[i].added, tasks[j].added)
            self.assertGreater(j - i, 1)
        data = {k: sample[k] for k in ("format", "seed", "sample_sha256")}
        answers: list[str | None] = [best(t.day).raw().decode() for t in tasks]
        self.assertEqual(replay({**data, "replies": answers})["pair_passes"], [True] * 4)
        answers[0] = None
        answers[1] = "text before JSON"
        checked = replay({**data, "replies": answers})
        self.assertIsNone(checked["items"][0])
        self.assertEqual(checked["items"][1]["reason"], "malformed")
        self.assertEqual(checked["pair_passes"], [None, False, True, True])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "saved.json"
            path.write_text(encode({**data, "replies": answers}))
            with redirect_stdout(io.StringIO()) as out:
                main(["--replay", str(path)])
            self.assertEqual(json.loads(out.getvalue()), checked)

    @patch("iraa.priority.cases.pair", tiny)
    def test_reject_unrelated_records_and_oversized_answers(self):
        sample = dataset()
        data = {k: sample[k] for k in ("format", "seed", "sample_sha256")}
        data["replies"] = [None] * 8
        for edit in (
            {"format": "iraa-reserve-practice/1"},
            {"sample_sha256": "f" * 64},
            {"seed": float(DEFAULT)},
            {"scores": []},
            {"replies": [None] * 7},
            *({"replies": [s] + [None] * 7} for s in (True, 1, "  ", {}, "🙃" * (LIMIT // 2 + 1))),
        ):
            with self.assertRaises(ValueError):
                replay({**data, **edit})
        for seed in (True, -(2**53), 2**53 - 3):
            with self.assertRaises(ValueError):
                dataset(seed)

    def test_public_page_is_tied_to_the_practice_documents_and_code(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "priority.html"
        page = path.read_text()
        raw = page.split('id="study">', 1)[1].split("</script>", 1)[0]
        sample = json.loads(raw)
        self.assertEqual(
            digest(sample["documents"]), "c05185f1146485635042ccf0d5e9bb0a1492bd4f84ca1dfea6bb4d1c1c219ead"
        )
        self.assertEqual(set(sample), {"format", "seed", "limit", "pairs", "documents", "sample_sha256"})
        self.assertEqual(
            sample["sample_sha256"], digest({k: v for k, v in sample.items() if k != "sample_sha256"})
        )
        for doc in sample["documents"]:
            self.assertEqual(set(json.loads(doc)), {"request", "eligible", "teachers", "calls"})
        code = page.split("<script>", 1)[1].split("</script>", 1)[0]
        pin = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + pin + "'", page)
        self.assertNotRegex(page, r"(?i)fetch\(|src=|XMLHttpRequest|innerHTML|https?://|localStorage|\{\{")
        self.assertEqual(len(re.findall(' id="study"', page)), 1)
        # The full generator replay runs separately. Keep the unit suite small.
        with patch("iraa.priority.practice.dataset", return_value=sample):
            self.assertEqual(page, render())
            with redirect_stdout(io.StringIO()):
                main(["--verify", str(path)])
