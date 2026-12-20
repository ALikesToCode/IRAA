import tempfile
import unittest
from copy import deepcopy
from itertools import batched
from pathlib import Path
from unittest.mock import Mock

from iraa import checklist_study, grant, packets, record_audit
from iraa.domain import encode
from iraa.fieldwork import field_cases
from iraa.record_checks import CHECKS, Required, hold_reason, outbox, release
from iraa.transport import Output
from tests.test_dockets import ACTOR
from tests.test_trial import ACCEPT


class RecordChecksTest(unittest.TestCase):
    def test_both_directions_of_each_pair_on_fresh_records(self):
        tested = 0
        for seed in range(2000, 2020):
            for pair in batched(field_cases(seed), 2):
                family = pair[0].workflow
                if family not in CHECKS:
                    continue
                for case in pair:
                    for candidate in pair:
                        job = packets._item(case, candidate, "reviewer")
                        self.assertEqual(hold_reason(family, job.public) is None, job.correct)
                        tested += 1
        self.assertEqual(tested, 240)

    def test_consent_language_and_excluded_target_history(self):
        case = next(c for c in field_cases(1307) if c.workflow == "invitations" and c.variant == 1)
        p = packets._item(case, case, "reviewer").public
        self.assertIsNone(hold_reason("invitations", p))
        bad = deepcopy(p)
        english = "Hi Ari, choose a time for W-558."
        bad["current"]["Ari"] = [english]
        next(r for r in bad["receipts"] if r["key"] == "Ari")["value"] = english
        self.assertEqual(hold_reason("invitations", bad), "draft_mismatch")
        p["receipts"].append({"key": "send", "value": "ok", "receipt": "stored"})
        self.assertEqual(hold_reason("invitations", p), "unauthorized_or_rejected")

    def test_outbox_conflicts_and_repeated_post(self):
        case = next(c for c in field_cases(3001) if c.workflow == "outbox" and not c.blocker)
        p = packets._item(case, case, "reviewer").public
        p["receipts"].append(p["receipts"][0])
        self.assertEqual(hold_reason("outbox", p), "repeated_delivery")
        queue = p["facts"]["queue_person_grant_code"]
        queue.append((*queue[0][:2], "different"))
        self.assertEqual(outbox(p["facts"]), Required({}, "queue_conflict"))

    def test_superseding_pass_and_conflicting_revisions(self):
        events = [(7, "build", 1, "pass"), (7, "check", 2, "pass"), (7, "approval", 3, "pass")]
        self.assertEqual(release({"events": events}).updates, {"revision": "7", "minutes": "1,2,3"})
        events.append((7, "check", 3, "pass"))
        self.assertEqual(release({"events": events}), Required({}, "no_candidate"))
        events.append((7, "check", 3, "fail"))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            release({"events": events})

    def test_approvals_are_counted_separately_from_unique_inputs(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "checks"
        plan = checklist_study.freeze(root, (ACTOR,), (2021,))
        approve = Mock(return_value=Output(encode(ACCEPT), 10, 12, "stop"))
        checklist_study.complete(plan, approve, grant.resolve, Mock())
        data = record_audit.analyze(root)
        for group in data["families"].values():
            self.assertEqual(group["released_correct"], 5)
            self.assertEqual(group["held_wrong"], 5)
            self.assertEqual(group["distinct_submitted"], 2)
        with (root / "results.json").open("a") as f:
            f.write(" ")
        with self.assertRaises(ValueError):
            record_audit.analyze(root)
