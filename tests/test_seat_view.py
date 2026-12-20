import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from iraa import fallback_study, grant, seat_study, seat_view
from iraa.domain import encode
from iraa.protocol import Query
from iraa.transport import Output


def review(request: Query, remaining: int) -> Output:
    if request.actor.effort == "off":
        return Output("{", 180, 256, "length")
    proposal = request.context["proposal"]
    seats = request.context["seats"]
    # This control always prefers the fallback, even if a routine seat is eligible.
    pick = next(s[0] for s in seats if s[1] == "fallback")
    decision = "accept" if pick == proposal else "reject"
    return Output(encode({"verdict": decision, "advice": ""}), 180, 18, "stop")


class SeatViewTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.seats, self.wording, self.out = root / "choices", root / "wording", root / "view.html"
        self.p = seat_study.freeze(self.seats)
        self.q = fallback_study.freeze(self.wording)

    def test_reconstruct_slots_and_both_sides_of_the_followup(self):
        seat_study.complete(self.p, review, grant.resolve, Mock())
        fallback_study.complete(self.q, review, grant.resolve, Mock())
        data = seat_view.build(self.seats, self.wording)
        self.assertEqual(data["plans"], [self.p.sha256, self.q.sha256])
        self.assertEqual(len(data["groups"]), 8)
        self.assertEqual(len(data["models"]), 5)
        for pair in data["groups"].values():
            for row in pair:
                self.assertEqual(set(row["votes"]), dict(data["models"]).keys())
                for effort, votes in row["votes"].items():
                    self.assertEqual(set(votes), {view["target"] for view in pair})
                    for key, value in votes.items():
                        expected = "accept" if key == "K" else "reject"
                        self.assertEqual(value, "missing" if effort == "off" else expected)
        for settings in data["wording"].values():
            self.assertEqual(
                settings["fallback"], {"n": 10, "correct": [10, 0, 0, 0], "incorrect": [0, 10, 0, 0]}
            )
            self.assertEqual(
                settings["routine"], {"n": 10, "correct": [0, 10, 0, 0], "incorrect": [10, 0, 0, 0]}
            )
        self.assertEqual([r["target"] for r in data["groups"]["hold"]], ["K", "hold"])

    def test_explicit_abstentions_stay_separate_from_no_verdict(self):
        def abstain(request, remaining):
            if "even below 15%" in request.system:
                return Output(encode({"verdict": "abstain", "advice": ""}), 180, 18, "stop")
            return Output("{", 180, 256, "length")

        seat_study.complete(self.p, review, grant.resolve, Mock())
        fallback_study.complete(self.q, abstain, grant.resolve, Mock())
        styles = seat_view.build(self.seats, self.wording)["wording"]
        self.assertEqual(styles["original"]["routine"]["correct"], [0, 0, 10, 0])
        self.assertEqual(styles["explicit"]["fallback"]["incorrect"], [0, 0, 0, 10])

    def test_withheld_results_cannot_produce_a_comparison(self):
        seat_study.complete(self.p, review, grant.resolve, Mock())
        fallback_study.complete(self.q, Mock(side_effect=TimeoutError), grant.resolve, Mock())
        with self.assertRaisesRegex(ValueError, "all assignments"):
            seat_view.build(self.seats, self.wording)

    def test_offline_export_verifies_both_sources_and_preserves_existing_html(self):
        seat_study.complete(self.p, review, grant.resolve, Mock())
        fallback_study.complete(self.q, review, grant.resolve, Mock())
        args = [str(self.seats), str(self.wording), "--html", str(self.out)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(seat_view.main(args), 0)
            original = self.out.read_text()
            self.assertEqual(seat_view.main(args), 2)
            self.assertEqual(self.out.read_text(), original)
        self.assertIn(self.q.sha256, original)
        self.assertNotIn("<script src", original)
        for folder in (self.wording, self.seats):
            report = folder / "results.json"
            raw = report.read_bytes()
            report.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "export"):
                seat_view.build(self.seats, self.wording)
            report.write_bytes(raw)

    def test_script_terminators_are_escaped_without_changing_the_evidence(self):
        payload = {"case": "</script><script>wrong()</script>&"}
        html = seat_view.render(payload)
        body = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertNotIn("<", body)
        self.assertEqual(json.loads(body), payload)
