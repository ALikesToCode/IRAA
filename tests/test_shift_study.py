import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import shift_study, shifts
from iraa.cli import dispatch, parser
from iraa.domain import digest, encode
from iraa.transport import Output, ProviderError
from tests.test_transfer import resolve
from tests.test_trial import DONE, MODEL, OTHER


def reference(cases):
    by_facts = {digest(c.facts): c.alternatives[0] for c in cases}

    def infer(query, deadline):
        answer = DONE
        if query.stage == "write":
            changes = by_facts[digest(query.context["facts"])]
            answer = {"writes": [asdict(w) for w in changes]}
        return Output(encode(answer), 100, 100, "stop")

    return infer


class ShiftStudyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "local"
        self.command = ["shifts", str(self.root)]

    def test_two_roles_have_the_packet_facts_with_fresh_matched_calls(self):
        with patch("iraa.cli.ollama.resolve", side_effect=resolve):
            flags = ["--model", MODEL.label, "--model", OTHER.label, "--freeze-only"]
            frozen = dispatch(parser().parse_args(self.command + flags))
        plan = shift_study.load(self.root)
        self.assertEqual(frozen["plan_sha256"], plan.sha256)
        self.assertEqual(frozen["planned"], 48)
        items = plan.design.items()
        self.assertEqual(len({c.id for c in items}), 24)
        self.assertEqual(
            [c.brief() for c in items],
            [c.brief() for role in ("worker", "reviewer") for c in shifts.cases(733, role)],
        )
        schedule = plan.design.schedule()
        self.assertEqual([t.case for t in schedule[:24]], [t.case for t in schedule[24:]])
        seen = Mock(side_effect=reference(items))
        receipt = shift_study.complete(plan, seen, resolve, Mock())
        self.assertEqual((receipt["new_trials"], seen.call_count), (48, 96))
        self.assertEqual({c.args[0].token_limit for c in seen.call_args_list}, {2048})
        for call in seen.call_args_list:
            self.assertNotIn("alternatives", call.args[0].context)
        with patch("iraa.cli.ollama.infer") as backend, patch("iraa.cli.ollama.resolve") as lookup:
            verified = dispatch(parser().parse_args(self.command + ["--verify"]))
            self.assertEqual(verified["new_trials"], 0)
            scores = dispatch(parser().parse_args(self.command + ["--report"]))["models"]
            backend.assert_not_called()
            lookup.assert_not_called()
        for score in scores.values():
            self.assertEqual(score["worker"]["products"]["choices_matching"], 144)
            self.assertEqual(score["reviewer"]["products"]["right_witness"], 6)
            for data in score.values():
                self.assertEqual(data["outcomes"]["pairs_verified"], 6)

    def test_failed_provider_keeps_first_reservation_and_withholds_its_group(self):
        plan = shift_study.freeze(self.root, (MODEL,), (733,))
        with self.assertRaises(ProviderError):
            shift_study.complete(plan, Mock(side_effect=ProviderError("offline")), resolve, Mock())
        saved = plan.file(0).read_bytes()
        receipt = shift_study.complete(plan, reference(plan.design.items()), resolve, Mock())
        self.assertEqual((receipt["ungraded"], receipt["new_trials"]), (1, 23))
        self.assertEqual(plan.file(0).read_bytes(), saved)
        roles = shift_study.analyze(plan)["models"][MODEL.label]
        self.assertEqual(sum(row["products"] is None for row in roles.values()), 1)

    def test_drift_in_actor_plan_or_results_blocks_use(self):
        plan = shift_study.freeze(self.root, (MODEL,), (733,))
        with self.assertRaisesRegex(ValueError, "identity"):
            shift_study.complete(plan, Mock(), lambda _: replace(MODEL, sha256="4" * 64), Mock())
        self.assertFalse(plan.file(0).exists())
        with self.assertRaisesRegex(ValueError, "missing shifts"):
            shift_study.complete(plan, Mock(), resolve, Mock(), offline=True)
        shift_study.complete(plan, reference(plan.design.items()), resolve, Mock())
        (self.root / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            shift_study.complete(plan, Mock(), resolve, Mock(), offline=True)
        marker = self.root / "shifts.json"
        data = json.loads(marker.read_text())
        data["manifest"]["design"]["seeds"] = [734]
        marker.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "changed"):
            shift_study.load(self.root)

    def test_first_interruption_skips_reserved_call_and_preserves_partial_evidence(self):
        plan = shift_study.freeze(self.root, (MODEL,), (733,))
        plan.file(0).write_text('{"start":')
        backend = Mock(side_effect=reference(plan.design.items()))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            shift_study.complete(plan, backend, resolve, Mock())
        self.assertEqual(backend.call_count, 46)
        self.assertEqual(plan.file(0).read_text(), '{"start":')
        self.assertFalse((self.root / "receipt.json").exists())
        self.assertEqual(shift_study.analyze(plan)["coverage"], {"interrupted": 1, "finished": 23})
