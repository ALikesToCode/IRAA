import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa.domain import digest, encode
from iraa.packet_evidence import attestation, responses


class PacketEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_require_one_measurement_per_response(self):
        score = {
            "participant_label": "test",
            "manifest_sha256": digest("plan"),
            "response_sha256": [digest(n) for n in range(4)],
        }
        data = {
            "setting": "test",
            "manifest_sha256": score["manifest_sha256"],
            "response_sha256": score["response_sha256"],
            "reads": [1, 2, 2, 1],
            "identity_confirmed": True,
            "other_tools": [0] * 4,
            "elapsed_ms": [1, 2, 3, 4],
            "outputs": [9, 8, 7, 6],
        }
        path = self.root / "measurement.json"
        path.write_text(encode(data))
        row = attestation(path, score, max_reads=2)
        self.assertEqual((row["elapsed_ms"], row["output_tokens"], row["procedure"]), (10, 30, "matched"))
        self.assertEqual(attestation(path, score, max_reads=1)["procedure"], "departure")
        for invalid in (0, -1, True):
            with self.assertRaises(ValueError):
                attestation(path, score, max_reads=invalid)
        for k in ("reads", "other_tools", "elapsed_ms", "outputs"):
            path.write_text(encode(data | {k: [1, 1, 1]}))
            with self.assertRaisesRegex(ValueError, k):
                attestation(path, score, max_reads=2)

    def test_incomplete_and_aliased_packets(self):
        actor = self.root / "test"
        actor.mkdir()
        paths = [actor / f"answer-{n}.json" for n in range(1, 5)]
        paths[3].write_text("{}")
        paths[1].write_text("{}")
        proof, found = responses(self.root, "test", 4)
        self.assertEqual(found, [paths[1], paths[3]])
        proof.write_text("{}")
        with self.assertRaisesRegex(ValueError, "without all responses"):
            responses(self.root, "test", 4)
        for p in (paths[0], paths[2]):
            p.write_text("{}")
        self.assertEqual(responses(self.root, "test", 4), (proof, paths))
        with self.assertRaises(ValueError):
            responses(self.root, "../test", 4)
        with self.assertRaises(ValueError):
            responses(self.root, "test", 0)
        (actor / "answer-5.json").symlink_to(self.root / "nonexistent")
        with self.assertRaises(ValueError):
            responses(self.root, "test", 5)
