import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import collection, form_study, grant, shift_forms, shifts
from iraa.domain import digest, encode
from iraa.environment import Workspace
from iraa.protocol import observation, query
from iraa.transport import Output, ProviderError
from tests.test_transfer import resolve
from tests.test_trial import DONE, MODEL, OTHER


def reference(samples, fail_form=None):
    answers = {digest(c.brief()): c for c in samples}

    def infer(req, _deadline):
        reply = DONE
        if req.stage == "write":
            case = answers[
                digest({k: req.context[k] for k in ("fields", "request", "facts", "block_reasons")})
            ]
            changes = [asdict(w) for w in case.alternatives[0]]
            if fail_form and case.workflow.endswith("~" + fail_form):
                changes[0]["value"] += "?"
            reply = {"writes": changes}
        return Output(encode(reply), 100, 10, "stop")

    return infer


class LayoutTest(unittest.TestCase):
    def test_all_forms_describe_the_same_shifts_and_source_repeats_the_actual_payload(self):
        original = shifts.cases(1213, "worker")
        forms = shift_forms.samples(1213)
        actor = grant.resolve("gpt-6-luna@high")
        self.assertEqual(len({c.id for c in forms}), 60)
        self.assertEqual(len({digest(c.brief()) for c in forms}), 48)

        def payload(case, seed):
            visible = observation(case, Workspace(case), case.initial(), {}, [])
            return grant.payload(query(actor, "write", visible, seed, 2048))

        for i, c in enumerate(forms):
            source = original[i % 12]
            self.assertEqual(c.facts, source.facts)
            self.assertEqual(c.variant, source.variant)
            self.assertEqual(c.seed, source.seed)
            form = c.workflow.split("~")[1]
            fields = {w.key: w.value for w in c.alternatives[0]}
            path = shift_forms.decode_trace(form, fields)
            self.assertEqual(path, source.alternatives[0][0].value)
            self.assertEqual(fields["balances"], source.alternatives[0][1].value)
            if form in ("source", "repeat"):
                self.assertEqual(payload(c, 1), payload(source, 2))
            else:
                self.assertNotEqual(payload(c, 1), payload(source, 1))
            self.assertNotIn(c.workflow, encode(payload(c, 1)))
            self.assertNotIn("alternatives", encode(payload(c, 1)))

    def test_missing_blocks_misplaced_delimiters_and_unrequested_formats_are_rejected(self):
        blocks = {"minutes_01_04": "ABCD", "minutes_05_08": "----", "minutes_09_12": "BCDA"}
        self.assertEqual(shift_forms.decode_trace("blocks", blocks), "ABCD----BCDA")
        bad = {**blocks, "minutes_01_04": "ABCD-", "minutes_05_08": "---"}
        self.assertFalse(shift_forms.decode_trace("blocks", bad))
        self.assertFalse(shift_forms.decode_trace("blocks", {"trace": "ABCD----BCDA"}))
        for bad_trace in ("ABCDEF------", "AB,,C,D,E,F,-,-,-,-,-,-", "A,B,C,D,E,F, -,-,-,-,-,-"):
            self.assertFalse(shift_forms.decode_trace("commas", {"trace": bad_trace}))
        with self.assertRaisesRegex(ValueError, "original planning"):
            shift_forms.present(shifts.cases(4, "worker")[0], "unknown")


class StudyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "test"
        self.study = form_study.freeze(self.root, (MODEL,), (1213,))
        self.samples = self.study.design.items()

    def test_identical_work_scores_equally_and_verification_is_offline(self):
        run = Mock(side_effect=reference(self.samples))
        result = form_study.complete(self.study, run, resolve, Mock(), workers=3, limit=7)
        self.assertEqual(result, {"planned": 60, "new_trials": 7, "remaining": 53})
        self.assertFalse((self.root / "receipt.json").exists())
        self.assertEqual(form_study.complete(self.study, run, resolve, Mock(), workers=2)["new_trials"], 53)
        self.assertEqual(run.call_count, 120)
        self.assertEqual({call.args[0].token_limit for call in run.call_args_list}, {2048})
        data = form_study.analyze(self.study)["models"][MODEL.label]
        for form, info in data["forms"].items():
            self.assertEqual(info["outcomes"]["pairs_verified"], 6)
            self.assertEqual(info["products"]["matching_decisions"], 144)
            self.assertEqual(info["products"]["inconsistent"], 0)
            if form != "source":
                self.assertEqual(data["against_source"][form]["pair_margin_by_seed"], {"1213": 0})
        report = collection.snapshot(self.root.parent, ["test"], [])
        self.assertEqual(report["studies"]["runs"]["test"]["ungraded"], 0)
        with (
            patch("iraa.grant.preflight") as key,
            patch("iraa.grant.infer") as service,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(form_study.main([str(self.root), "--verify"]), 0)
            service.assert_not_called()
            key.assert_not_called()

    def test_lose_pairs_in_one_arm_only_and_keep_unsupported_claims(self):
        form_study.complete(self.study, reference(self.samples, "commas"), resolve, Mock())
        result = form_study.analyze(self.study)["models"][MODEL.label]
        flawed = result["forms"]["commas"]
        self.assertEqual(flawed["outcomes"]["claims"]["false_done"], 12)
        self.assertEqual(flawed["products"]["readable"], 0)
        self.assertEqual(flawed["products"]["balances"], 12)
        self.assertEqual(result["against_source"]["commas"]["pairs_lost"], 6)
        self.assertEqual(result["against_source"]["commas"]["cases_lost"], 12)
        self.assertEqual(result["against_source"]["blocks"]["pairs_lost"], 0)

    def test_outages_keep_the_original_slot_and_withhold_affected_comparisons(self):
        with self.assertRaises(ProviderError):
            form_study.complete(self.study, Mock(side_effect=ProviderError("unavailable")), resolve, Mock())
        first = self.study.file(0).read_bytes()
        data = form_study.complete(self.study, reference(self.samples), resolve, Mock())
        self.assertEqual((data["ungraded"], data["new_trials"]), (1, 59))
        self.assertEqual(first, self.study.file(0).read_bytes())
        group = form_study.analyze(self.study)["models"][MODEL.label]
        form = self.study.design.schedule()[0].case.workflow.split("~")[1]
        self.assertIsNone(group["forms"][form]["products"])
        for arm, stats in group["against_source"].items():
            self.assertEqual(stats is None, form in ("source", arm))

    def test_reject_open_or_mismatched_assignments_and_changed_exports(self):
        with self.assertRaisesRegex(ValueError, "verification"):
            form_study.complete(self.study, Mock(), Mock(), Mock(), offline=True)
        with self.assertRaisesRegex(ValueError, "frozen"):
            form_study.complete(self.study, Mock(), lambda _: OTHER, Mock())
        self.assertFalse(self.study.file(0).exists())
        form_study.complete(self.study, reference(self.samples), resolve, Mock())
        (self.root / "results.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            form_study.complete(self.study, Mock(), Mock(), Mock(), offline=True)
        path = self.root / "forms.json"
        doc = json.loads(path.read_bytes())
        doc["manifest"]["forms"].pop()
        path.write_text(encode(doc))
        with self.assertRaisesRegex(ValueError, "changed"):
            form_study.load(self.root)

    def test_no_unrequested_collection_or_retry_of_an_open_slot(self):
        self.study.file(0).write_text("{")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            form_study.complete(self.study, Mock(), Mock(), Mock())
        self.assertFalse(self.study.file(1).exists())
        with patch("iraa.grant.preflight") as key, redirect_stderr(io.StringIO()):
            for flags in (["--resume"], ["--verify", "--grant"], ["--verify", "--limit", "2"]):
                with self.assertRaises(SystemExit):
                    form_study.main([str(self.root), *flags])
            key.assert_not_called()
