import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock

from iraa import grant, handoff_study, release_audit
from iraa.dockets import locate, study
from iraa.domain import encode
from iraa.transport import Output, ProviderError
from tests.test_checked_review import worker
from tests.test_dockets import ACTOR
from tests.test_review_overlap import response


def faulty_review(q, ms):
    if "base" not in locate(q.context["facts"]):
        return worker(q, ms)
    answer = (
        {"writes": [{"key": "verdict", "value": "approve"}]}
        if q.stage == "write"
        else {"status": "done", "reason": "none"}
    )
    return Output(encode(answer), 12, 6, "stop")


class ReleaseAuditTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def block(self, seed, *, size=12, failure=False):
        journal = study.freeze(self.root / f"input{seed}", (ACTOR,), (seed,), size, ("receipt", "review"))
        study.complete(journal, faulty_review, grant.resolve, Mock())
        plan = handoff_study.freeze(self.root / f"review{seed}", journal.root.name, ACTOR)
        if failure:
            broken = Mock(side_effect=ProviderError("test"))
            with self.assertRaises(ProviderError):
                handoff_study.complete(plan, broken, grant.resolve, Mock())
        handoff_study.complete(plan, Mock(return_value=response("accept")), grant.resolve, Mock())
        return plan.root

    def test_count_repeated_jobs_once_per_distinct_bad_proposal(self):
        folders = [self.block(1801), self.block(1811)]
        report = release_audit.audit(folders)
        self.assertEqual(report["jobs"], 24)
        self.assertEqual(report["worker_holds"], 0)
        selected = report["summary"]["reviewer"]
        self.assertEqual(selected["wrong_by_family"], {"receipt": 6, "review": 6})
        self.assertEqual((selected["wrong"], selected["distinct_wrong"]), (12, 4))
        self.assertEqual(selected["usage"]["calls"], 8)
        sub = report["summary"]["substitute"]
        self.assertEqual((sub["correct"], sub["wrong"], sub["held"]), (12, 6, 6))
        self.assertEqual(sub["unsupported"], {"wrong": 6, "distinct_wrong": 2})
        self.assertEqual(sub["supported"]["wrong"], 0)
        self.assertEqual(sub["wrong_avoided"], 6)
        self.assertEqual(sub["usage"]["calls"], 4)
        self.assertEqual(report["summary"]["checks_only"]["held"], 18)
        self.assertEqual(report["summary"]["full"]["wrong"], 12)
        for block in report["blocks"]:
            self.assertEqual(len(block["rules"]["substitute"]["errors"]), 3)

    def test_missing_review_withholds_combined_summary(self):
        a, b = self.block(1801), self.block(1811, failure=True)
        report = release_audit.audit([a, b])
        self.assertIsNone(report["summary"])
        self.assertIsNotNone(report["blocks"][0]["rules"])
        self.assertIsNone(report["blocks"][1]["rules"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(release_audit.main([str(b)]), 1)

    def test_gap_in_a_control_view_still_withholds_the_block(self):
        journal = study.freeze(self.root / "source", (ACTOR,), (1801,), 12, ("review",))

        def broken(q, ms):
            if len(q.context["facts"]["journal"]) == 1:
                raise ProviderError("current view only")
            return faulty_review(q, ms)

        with self.assertRaises(ProviderError):
            study.complete(journal, broken, grant.resolve, Mock())
        study.complete(journal, faulty_review, grant.resolve, Mock())
        plan = handoff_study.freeze(self.root / "hosted", "source", ACTOR)
        handoff_study.complete(plan, Mock(return_value=response("accept")), grant.resolve, Mock())
        result = release_audit.audit([plan.root])
        self.assertEqual(result["blocks"][0]["journal_ungraded"], 1)
        self.assertEqual(result["blocks"][0]["receipt"]["worker_ungraded"], 0)
        self.assertIsNone(result["summary"])

    def test_reject_overlapping_seeds_different_sizes_and_changed_exports(self):
        a, b = self.block(1801), self.block(1811, size=24)
        with self.assertRaisesRegex(ValueError, "seed"):
            release_audit.audit([a, a])
        with self.assertRaisesRegex(ValueError, "queue size"):
            release_audit.audit([a, b])
        with (a / "results.json").open("a") as stream:
            stream.write(" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            release_audit.audit([a])
