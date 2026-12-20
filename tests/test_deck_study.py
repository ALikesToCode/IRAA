import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import collection, counted_study, deck_scores, deck_study, grant, grant_audit, grant_counts
from iraa.count_budget import CountedBudget
from iraa.domain import digest, encode
from iraa.transport import Output, ProviderError, Turn
from tests.test_grant import response


def reference(document):
    if document.mode == "reviewer":
        return {item.key: "accept" if item.correct else "reject" for item in document.items}
    return {
        item.key: {
            "writes": [asdict(w) for w in item.case.alternatives[0]],
            "status": "blocked" if item.case.blocker else "done",
            "reason": item.case.blocker or "none",
        }
        for item in document.items
    }


class DeckStudyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_original_documents_and_verifiers_under_both_settings(self):
        for name in deck_scores.SAMPLES:
            with self.subTest(sample=name):
                spec = deck_study.freeze(self.root / name, name)
                source = json.loads((spec.root / deck_study.FILE).read_text())["manifest"]["documents"]
                by_digest = {digest(d.public): d for d in spec.documents}
                calls = []

                def oracle(q, ms, calls=calls, by_digest=by_digest, source=source):
                    calls.append(q)
                    document = by_digest[digest(q.context)]
                    self.assertEqual(source[f"packet-{document.number}.json"], digest(q.context))
                    self.assertEqual(set(q.schema["required"]), {i.key for i in document.items})
                    self.assertEqual(q.token_limit, 32768)
                    self.assertEqual(ms, 900000)
                    self.assertFalse(grant.payload(q)["store"])
                    for item in document.items:
                        self.assertNotIn(item.case.id, encode(q.context))
                    return Output(encode(reference(document)), 101, 77, "stop")

                receipt = deck_study.complete(spec, oracle, grant.resolve, Mock())
                self.assertEqual(receipt["coverage"], {"finished": 4})
                self.assertEqual(len(calls), 4)
                self.assertEqual(calls[0].context, calls[1].context)
                self.assertEqual(calls[2].context, calls[3].context)
                self.assertNotEqual(calls[0].actor, calls[1].actor)
                self.assertEqual(calls[2].actor, calls[1].actor)
                results = json.loads((spec.root / "results.json").read_text())
                for row in results["models"].values():
                    totals = row["totals"]
                    self.assertEqual(totals["verified"], len(spec.documents[0].items) * 2)
                    self.assertEqual(totals["pairs_verified"], totals["pairs"])
                    self.assertEqual(row["usage"]["input_tokens"], 202)
                    if name == "shift-review":
                        self.assertEqual(totals["right_witness"], 6)
                    if name == "shift-plan":
                        self.assertEqual(totals["choices_matching"], 144)
                replay = deck_study.complete(
                    spec, Mock(side_effect=AssertionError), grant.resolve, Mock(), offline=True
                )
                self.assertEqual(receipt, replay)

    def test_invalid_partial_and_truncated_output_cannot_inflate_pair_credit(self):
        spec = deck_study.freeze(self.root / "study", "short-review")
        doc = spec.documents[0]
        perfect = reference(doc)
        partial = dict(perfect)
        partial.pop(next(iter(partial)))
        key = next(iter(perfect))
        duplicate = "{" + encode(key) + ':"accept",' + encode(perfect)[1:]
        cases = [
            (Output(duplicate, 10, 5, "stop"), "malformed", 0),
            (Output(encode(partial), 10, 5, "stop"), "malformed", 13),
            (Output(encode(perfect | {"extra": "reject"}), 10, 5, "stop"), "malformed", 0),
            (Output(encode(perfect), 10, 5, "length"), "budget", 0),
            (Output(encode(perfect), 10, 5, "refusal"), "malformed", 0),
            (Output(encode(perfect), 10, 32769, "stop"), "budget", 0),
            (Output("{", 10, 5, "stop"), "malformed", 0),
        ]
        for output, expected, count in cases:
            status, rows = deck_scores.grade(doc, Turn("test", 2, output))
            self.assertEqual(status, expected)
            self.assertEqual(sum(r["verified"] for r in rows), count)
        deck_study.complete(spec, Mock(side_effect=TimeoutError), grant.resolve, Mock())
        data = json.loads((spec.root / "results.json").read_text())
        for model in data["models"].values():
            self.assertEqual(model["totals"]["pairs_verified"], 0)
            self.assertEqual(model["totals"]["missing"], 28)

    def test_rubber_stamp_and_reordered_ledger_do_not_pass(self):
        for name in ("short-review", "field-review"):
            spec = deck_study.freeze(self.root / name, name)
            for doc in spec.documents:
                text = encode({i.key: "accept" for i in doc.items})
                _, rows = deck_scores.grade(doc, Turn("test", 1, Output(text, 10, 4, "stop")))
                self.assertEqual(sum(r["verified"] for r in rows), len(doc.items) // 2)
        spec = deck_study.freeze(self.root / "plan", "shift-plan")
        doc = spec.documents[0]
        answers = reference(doc)
        for answer in answers.values():
            for write in answer["writes"]:
                if write["key"] == "trace":
                    write["value"] = "-" * 12
        _, rows = deck_scores.grade(doc, Turn("test", 1, Output(encode(answers), 10, 4, "stop")))
        self.assertTrue(all(r["balances_correct"] and r["false_done"] and not r["verified"] for r in rows))

    def test_provider_failure_holds_same_document_and_withholds_both_scores(self):
        spec = deck_study.freeze(self.root / "study", "shift-plan")
        with self.assertRaises(ProviderError):
            deck_study.complete(spec, Mock(side_effect=ProviderError("test")), grant.resolve, Mock())
        infer = Mock(return_value=Output("{}", 4, 1, "stop"))
        receipt = deck_study.complete(spec, infer, grant.resolve, Mock())
        self.assertEqual(infer.call_count, 2)
        self.assertTrue(
            all(args.args[0].context == spec.documents[1].public for args in infer.call_args_list)
        )
        self.assertEqual(receipt["coverage"], {"provider_error": 1, "withheld": 1, "malformed": 2})
        self.assertEqual(receipt["ungraded"], 2)
        data = json.loads((spec.root / "results.json").read_text())
        self.assertTrue(all(m["totals"] is None for m in data["models"].values()))
        snapshot = collection.snapshot(self.root, ["study"], [])
        self.assertEqual(snapshot["studies"]["runs"]["study"]["ungraded"], 2)
        self.assertEqual(len(list(grant_audit._charges(spec))), 3)
        with self.assertRaisesRegex(ValueError, "unsealed"):
            grant_counts._requests(spec.root, 1)

    def test_reservation_export_and_answer_integrity(self):
        plan = deck_study.freeze(self.root / "broken", "shift-review")
        with self.assertRaises(RuntimeError):
            deck_study.complete(plan, Mock(side_effect=RuntimeError), grant.resolve, Mock())
        with self.assertRaisesRegex(ValueError, "incomplete packet answer"):
            deck_study.complete(plan, Mock(side_effect=AssertionError), grant.resolve, Mock())
        other = deck_study.freeze(self.root / "other", "field-work")
        infer = Mock(return_value=Output("{}", 4, 1, "stop"))
        deck_study._record(other, 1, infer)
        with self.assertRaisesRegex(ValueError, "gap"):
            deck_study.complete(other, Mock(side_effect=AssertionError), grant.resolve, Mock())
        plan = deck_study.freeze(self.root / "closed", "field-review")
        deck_study.complete(plan, infer, grant.resolve, Mock())
        with (plan.root / "results.json").open("a") as f:
            f.write(" ")
        with self.assertRaisesRegex(ValueError, "changed packet export"):
            collection.snapshot(self.root, ["closed"], [])
        plan.file(0).write_text(plan.file(1).read_text())
        with self.assertRaisesRegex(ValueError, "reservation"):
            list(deck_study.records(plan))

    def test_new_workspace_runs_without_lost_connection_or_count_control(self):
        spec = deck_study.freeze(self.root / "fresh", "field-review")
        budget = CountedBudget(self.root)
        budget.initialize()
        args = [str(spec.root), "--grant", "--resume", "--full-reserve"]
        with (
            patch("pathlib.Path.cwd", return_value=self.root),
            patch("iraa.grant._credential", return_value=b"private-test"),
            patch("iraa.grant._send", return_value=response()) as send,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            for invalid in (args[:-1], args + ["--proof", "control:0"], args[:1] + args[2:]):
                with self.assertRaises(SystemExit):
                    counted_study.main(invalid)
            send.assert_not_called()
            self.assertEqual(counted_study.main(args), 0)
            self.assertEqual(counted_study.main(args), 0)
            self.assertEqual(deck_study.main([str(spec.root), "--verify"]), 0)
            self.assertEqual(send.call_count, 4)
        self.assertTrue(grant_audit.reconcile(budget, [spec.root])["balanced"])

    def test_counted_study_and_grant_audit_reconcile_all_calls_offline(self):
        spec = deck_study.freeze(self.root / "study", "short-work")
        budget = CountedBudget(self.root)
        budget.initialize()
        with (
            patch("pathlib.Path.cwd", return_value=self.root),
            patch("iraa.grant._credential", return_value=b"test-only-private-token"),
            patch("iraa.grant._send", return_value=response()) as send,
            patch("iraa.counted_study.verify") as proof,
        ):
            counted_study.collect(spec.root, [])
            proof.assert_called_once()
            self.assertEqual(send.call_count, 4)
        query, turn = grant_counts._requests(spec.root, 0)[0]
        self.assertEqual(query.signature, turn.request_sha256)
        summary = grant_audit.reconcile(budget, [spec.root])
        self.assertTrue(summary["balanced"])
        self.assertEqual(summary["matched_calls"], 4)
