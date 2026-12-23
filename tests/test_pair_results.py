from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from iraa import (
    booking_packets,
    pair_results,
    release_packets,
    release_results,
    showcase_packets,
    showcase_results,
)
from iraa.domain import digest, encode


def submit(folder, decks):
    omitted = decks[0][0].case
    for i, deck in enumerate(decks, 1):
        answers = {
            item.key: {
                "writes": [asdict(write) for write in item.case.alternatives[0]],
                "status": "done",
                "reason": "none",
            }
            for item in deck
            if item.case is not omitted
        }
        (folder / "tested" / f"answer-{i}.json").write_text(encode(answers))
    return omitted


class PairResultsTests(TestCase):
    def test_replay_binds_misses_to_original_scores_and_withholds_incomplete_samples(self):
        reports = Path(self.enterContext(TemporaryDirectory()))
        desk, research, booking = (reports / k for k in ("release", "research", "booking"))
        labels = ("tested", "gap")
        release = release_results.prepare(desk, release_results.Design(labels, (7,)))
        expected = {}
        for role in release_results.ROLES:
            folder = release_results._folder(desk, 7, role)
            _, decks = release_packets._documents(7, role)
            expected[folder.name] = [submit(folder, decks).workflow]
        events = showcase_packets.prepare(research, (13, 19))
        (research / "tested").mkdir()
        _, decks = showcase_packets.verify(research)
        missed = submit(research, decks)
        expected["research"] = [f"{missed.seed}-{missed.workflow}"]
        ledger = booking_packets.prepare(booking, labels)
        _, pages = booking_packets.verify(booking, ledger["manifest_sha256"])
        expected["bookings"] = [submit(booking, [[t.item for t in page] for page in pages]).workflow]
        (booking / "gap" / "answer-3.json").write_text("{}")
        values = [
            release_results.analyze(desk, digest(release)),
            showcase_results.analyze(research, labels, events["manifest_sha256"]),
            booking_packets.analyze(booking, ledger["manifest_sha256"]),
        ]
        for name, value in zip(pair_results.REPORTS, values, strict=True):
            (reports / name).write_text(encode(value) + "\n")

        args = [
            "--reports",
            str(reports),
            "--release",
            str(desk),
            "--research",
            str(research),
            "--bookings",
            str(booking),
        ]
        out = io.StringIO()
        with redirect_stdout(out):
            pair_results.main(args)
        result = json.loads(out.getvalue())
        self.assertEqual(result["settings"]["tested"], expected)
        self.assertEqual(result["settings"]["gap"], dict.fromkeys(expected))
        self.assertEqual(result["sources"], dict(zip(pair_results.REPORTS, map(digest, values))))
        for token in ("writes", "response_sha256", "orders", "bulletins", str(reports)):
            self.assertNotIn(token, out.getvalue())
        saved = reports / "pairs.json"
        saved.write_text(out.getvalue())
        check = io.StringIO()
        with redirect_stdout(check):
            pair_results.main([*args, "--check", str(saved)])
        self.assertEqual(json.loads(check.getvalue()), {"verified": True, "report_sha256": digest(result)})

        alias = reports / "other"
        alias.symlink_to(desk, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "regular study"):
            pair_results.analyze(reports, alias, research, booking)

        # Reorder independent writes. The task and the misses stay the same, but the response differs.
        path = research / "tested" / "answer-2.json"
        answers = json.loads(path.read_text())
        next(iter(answers.values()))["writes"].reverse()
        path.write_text(encode(answers))
        with self.assertRaisesRegex(ValueError, "recorded evidence"):
            pair_results.analyze(reports, desk, research, booking)

    def test_miss_requires_a_pair_and_reconciles_with_the_published_total(self):
        totals = {"pairs": 1, "assigned": 2, "pairs_verified": 0}
        packet = {"procedure": "matched", "totals": totals}
        one = {"workflow": "one", "verified": True}
        self.assertEqual(pair_results._misses(packet, packet, [one, one | {"verified": False}]), ["one"])
        for rows in ([one], [one, one], [one, one | {"workflow": "two"}]):
            with self.assertRaisesRegex(ValueError, "coverage"):
                pair_results._misses(packet, packet, rows)
        missing = {"procedure": "missing", "received": 3}
        with self.assertRaisesRegex(ValueError, "incomplete"):
            pair_results._misses(missing | {"totals": totals}, missing, [])
        with self.assertRaisesRegex(ValueError, "recorded evidence"):
            pair_results._misses(missing | {"received": 2}, missing, [])
