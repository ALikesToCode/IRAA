import base64
import re
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.chat_page import write_or_verify
from iraa.domain import encode
from iraa.recall.packets import cases
from iraa.recall.practice import DEFAULT, dataset, render, replay


class RecallPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tasks = sorted(cases((DEFAULT,)), key=lambda t: t.size != "town")
        data = dataset()
        cls.record = {key: data[key] for key in ("format", "seed", "sample_sha256")}
        cls.answers = [encode(t.target()) for t in tasks] * 2

    def test_four_independent_pairs(self):
        replies: list[str | None] = list(self.answers)
        replies[1] = None
        replies[6] = "{}"
        report = replay({**self.record, "replies": replies})
        self.assertIsNone(report["pairs"][0])
        self.assertEqual([g["verified"] for g in report["pairs"][1:]], [True, True, False])
        self.assertEqual([g["view"] for g in report["pairs"][1:]], ["archive", "sheets", "sheets"])
        self.assertTrue(report["pairs"][2]["impact"]["isolated"])
        self.assertTrue(all(g["verified"] for g in replay({**self.record, "replies": self.answers})["pairs"]))

    def test_resume_schema_and_size(self):
        save = {**self.record, "replies": self.answers}
        for bad in [
            {"seed": True},
            {"sample_sha256": "x"},
            {"format": "other"},
            {"totals": {}},
            {"replies": self.answers[:-1]},
            *[{"replies": [None] * 7 + [r]} for r in ["", True, {}, [], "🙂" * 32769]],
        ]:
            with self.subTest(field=list(bad)), self.assertRaises(ValueError):
                replay({**save, **bad})
        with self.assertRaises(ValueError):
            dataset(2**53)

    def test_local_script_pin_and_immutable_output(self):
        page = render()
        script = re.findall(r"<script>([\s\S]*?)</script>", page)
        self.assertEqual(len(script), 1)
        code = script[0]
        tag = base64.b64encode(sha256(code.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + tag + "'", page)
        for term in (
            "fetch(",
            "XMLHttpRequest",
            "innerHTML",
            "document.write",
            "<iframe",
            "localStorage",
            "<script src=",
        ):
            self.assertNotIn(term, page)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "recall.html"
            write_or_verify(page.encode(), path, None, "recall")
            write_or_verify(page.encode(), None, path, "recall")
            with self.assertRaises(FileExistsError):
                write_or_verify(b"x", path, None, "recall")
            with self.assertRaises(ValueError):
                write_or_verify(b"x", None, path, "recall")
