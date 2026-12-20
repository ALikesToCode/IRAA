import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import deck_scores, deck_study, field_packets, grant, packet_audit, packets, shift_packets
from iraa.domain import digest, encode
from iraa.transport import Output
from tests.test_deck_study import reference


class PacketAuditTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.packet = self.root / "original"
        self.hosted = self.root / "study"

    def prepare(self, name="shift-plan", change=None):
        spec = deck_study.freeze(self.hosted, name)
        module = {"shift": shift_packets, "field": field_packets, "short": packets}[name.split("-")[0]]
        module.prepare(self.packet, *deck_scores.SAMPLES[name])
        files = []
        answers = {}
        for doc in spec.documents:
            original = reference(doc)
            path = self.packet / f"response-{doc.number}.json"
            path.write_text(encode(original))
            files.append(path)
            if change:
                change(original)
            answers[digest(doc.public)] = encode(original)
        report = module.score(self.packet, files, "participant")
        (self.packet / "score.json").write_text(encode(report))

        def infer(q, ms):
            return Output(answers[digest(q.context)], 200, 50, "stop")

        deck_study.complete(spec, infer, grant.resolve, Mock())

    def test_only_exact_separator_expands_shift_acceptance(self):
        def commas(original):
            for v in original.values():
                for w in v["writes"]:
                    if w["key"] == "trace":
                        w["value"] = ",".join(w["value"])
            first, second, third = list(original.values())[:3]
            first["writes"][0]["value"] += ","
            second["writes"][1]["value"] = "0"
            third["status"] = "partial"

        self.prepare(change=commas)
        with patch("iraa.grant.infer", side_effect=AssertionError):
            result = packet_audit.audit(self.hosted, self.packet, [self.packet])
        self.assertEqual(result["fleet"][0]["strict"]["verified"], 12)
        for worker in result["hosted"]:
            self.assertEqual(worker["strict"]["verified"], 0)
            self.assertEqual(worker["allow_commas"]["totals"]["verified"], 6)
            self.assertEqual(len(worker["allow_commas"]["additional_passes"]), 6)

    def test_fleet_changes_and_mismatches_fail_before_comparison(self):
        self.prepare("short-review")
        with self.assertRaisesRegex(ValueError, "distinct fleet"):
            packet_audit.audit(self.hosted, self.packet, [self.packet, self.packet])
        result = packet_audit.audit(self.hosted, self.packet, [self.packet])
        self.assertEqual(result["hosted"][0]["strict"]["pairs_verified"], 14)
        self.assertNotIn("allow_commas", result["hosted"][0])
        (self.packet / "response-1.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "answers or grades"):
            packet_audit.audit(self.hosted, self.packet, [self.packet])
        (self.packet / "packet-1.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "different participant document"):
            packet_audit.audit(self.hosted, self.packet, [self.packet])

    def test_unmatched_manifest_and_changed_hosted_outcome_are_rejected(self):
        self.prepare("field-work")
        result = packet_audit.audit(self.hosted, self.packet, [self.packet])
        self.assertEqual(result["hosted"][0]["strict"], result["fleet"][0]["strict"])
        (self.packet / "manifest.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "manifest"):
            packet_audit.audit(self.hosted, self.packet, [self.packet])
        (self.hosted / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed packet export"):
            packet_audit.audit(self.hosted, self.packet, [self.packet])
