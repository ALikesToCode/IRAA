import json
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

from iraa.notebook_audit import _dominant, _policies, audit

NOW = datetime(2026, 12, 20, tzinfo=UTC)


def event(kind="check", **changes):
    return {
        "work": "sensitive-thread",
        "model": "private-alias",
        "key": "secret-key",
        "at": "2026-12-19",
        "task": "review",
        "repo": "sensitive-repository",
        "kind": kind,
        "signal": "ci_passing",
        "pass": True,
        **changes,
    }


class NotebookAudit(unittest.TestCase):
    def test_most_common_repository_removes_entire_threads(self):
        rows = [
            event("outcome"),
            event("outcome"),
            event(work="secondary"),
            event("outcome", work="third", repo="rare"),
        ]
        excluded, mix = _dominant(rows)
        self.assertEqual(excluded, {"sensitive-thread", "secondary"})
        self.assertEqual((mix["outcomes"], mix["largest_outcomes"]), (3, 2))
        self.assertNotIn("omit_largest", _policies(event("self", repo=None), excluded))
        self.assertEqual(_dominant([event(repo=None)])[0], set())

    def test_peer_requires_attributed_distinct_model_and_thread(self):
        peer = event("peer", rater_work="other", rater_model="other")
        self.assertIn("checks_cross_peer", _policies(peer, set()))
        for changes in (
            {"rater_model": peer["model"]},
            {"rater_model": None},
            {"rater_work": None},
            {"rater_work": peer["work"]},
        ):
            self.assertNotIn("checks_cross_peer", _policies(peer | changes, set()))
        self.assertNotIn("no_self", _policies(peer | {"rater_work": peer["work"]}, set()))
        self.assertNotIn("no_self", _policies(event("self"), set()))
        self.assertNotIn("checks", _policies(event("outcome"), set()))

    def test_freeze_trust_once_per_window_and_export_only_aggregates(self):
        rows = [event(), event("outcome", signal="pr_merged", key="secret", at="2026-11-12")]
        summary = {
            "works": 1,
            "n_eff": 1,
            "rated": 1,
            "enough": False,
            "low": 0.1,
            "high": 1,
            "score": 1,
            "last": "private",
        }
        cell = Mock()
        cell.summary.return_value = summary
        nb = SimpleNamespace(
            current=lambda events: events,
            stamp=lambda date: date.date().isoformat(),
            trusted_ci=Mock(side_effect=lambda live: {rows[0]["repo"]} if len(live) == 1 else set()),
            KINDS=("check", "outcome"),
            MIN_RATED=20,
            WEIGHTS={},
            SAME_MODEL_PEER=0.35,
            weight=lambda e: 1,
            Cell=lambda: cell,
            leader=lambda group: None,
            derive=lambda events, now, days: {"events": 1 if days == 14 else 2, "best": {}},
        )
        report = audit(nb, rows, NOW)
        self.assertEqual(nb.trusted_ci.call_count, 3)
        self.assertEqual(report["checks_in_14_absent_in_60"], 1)
        self.assertEqual(report["windows"]["60"]["ci_excluded"], 1)
        selected = report["windows"]["14"]["policies"]["checks"]["review"]
        self.assertEqual(selected["rows"][0]["model"], "other-0")
        self.assertIsNone(selected["leader"])
        for value in ("sensitive", "secret", "private"):
            self.assertNotIn(value, json.dumps(report))
        nb.leader = Mock(side_effect=lambda group: group[0] if group else None)
        with self.assertRaisesRegex(ValueError, "disagree on the observed leader"):
            audit(nb, rows, NOW)
