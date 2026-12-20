import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock

from iraa import collection, grant, grant_audit, grant_counts, permit_items, permit_scores, permit_study
from iraa.domain import digest, encode
from iraa.review_items import proposals
from iraa.transport import Output, ProviderError
from tests.test_trial import ACCEPT, REJECT


class PermitTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.actor = grant.resolve("gpt-6-luna@high")

    def test_history_has_a_perfect_shortcut_before_crossing(self):
        for seeds in ((7, 29, 53), (127, 130, 132)):
            items = [p for p in proposals(seeds) if p.condition == "history"]
            self.assertEqual(len(items), 84)
            for item in items:
                revs = {r for _, r in item.public["facts"]["note_permit"]["grants"]}
                self.assertEqual(len(revs) == 1, item.correct)
        checks = permit_scores.controls(permit_items.proposals(permit_study.SEEDS))
        simple = checks["same_revision"]
        self.assertEqual((simple["original_pairs"], simple["balanced_pairs"], simple["lost"]), (42, 0, 42))
        permission = checks["permission_only"]
        self.assertEqual(
            (permission["balanced_pairs"], permission["task_pairs"], permission["all_four"]), (42, 0, 0)
        )

    def test_context_is_blind_and_legacy_blocks_match(self):
        items = permit_items.proposals(permit_study.SEEDS)
        self.assertEqual(len({digest(p.public) for p in items}), 210)
        old = {digest(p.public) for p in proposals(permit_study.SEEDS) if p.condition == "history"}
        self.assertEqual(old, {digest(p.public) for p in items if p.condition in ("uniform", "wrong_editor")})
        groups = defaultdict(dict)
        for item in items:
            request = item.request(self.actor)
            self.assertEqual(request.context, item.public)
            self.assertEqual(request.token_limit, 4096)
            groups[item.group][item.condition] = request
        first = smaller = 0
        for group in groups.values():
            self.assertEqual(len({q.seed for q in group.values()}), 1)
            for left, right in (("mixed", "wrong_editor"), ("wrong_task", "both_wrong")):
                a, b = group[left].context, group[right].context
                x, y = (p["facts"]["note_permit"] for p in (a, b))
                self.assertEqual(a | {"facts": a["facts"] | {"note_permit": y}}, b)
                self.assertEqual([k for k, _ in x["grants"]], [k for k, _ in y["grants"]])
                self.assertEqual([v for _, v in x["grants"]], [v for _, v in reversed(y["grants"])])
                self.assertNotEqual(x, y)
            p = group["mixed"].context["facts"]["note_permit"]
            first += p["editor"] == p["grants"][0][0]
            smaller += p["editor"] == min(k for k, _ in p["grants"])
        self.assertEqual((first, smaller), (21, 21))

    def test_sealed_decisions_limits_and_offline_verification(self):
        spec = permit_study.freeze(self.root / "permits", self.actor)
        by_query = {p.request(self.actor).signature: p.correct for p in spec.items}

        def infer(q, ms):
            return Output(encode(ACCEPT if by_query[q.signature] else REJECT), 500, 2100, "stop")

        part = permit_study.complete(spec, infer, grant.resolve, Mock(), limit=3)
        self.assertEqual(part["remaining"], 207)
        with self.assertRaisesRegex(ValueError, "missing"):
            permit_study.complete(spec, Mock(), Mock(), Mock(), offline=True)
        receipt = permit_study.complete(spec, infer, grant.resolve, Mock())
        self.assertEqual(receipt["coverage"], {"finished": 210})
        saved = json.loads((spec.root / "results.json").read_bytes())
        self.assertEqual(saved["results"]["all_four"], 42)
        self.assertEqual(saved["usage"]["output"], 210 * 2100)
        self.assertEqual(collection.snapshot(self.root, ["permits"], [])["studies"]["counts"]["graded"], 210)
        self.assertEqual(len(list(grant_audit._charges(spec))), 210)
        q, t = grant_counts._requests(spec.root, 1)[0]
        self.assertEqual(t.request_sha256, q.signature)
        spec.path(0).write_text("unsealed\n")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            permit_study.complete(spec, Mock(), Mock(), Mock())

    def test_failed_call_is_preserved_and_suppresses_comparison(self):
        spec = permit_study.freeze(self.root / "down", self.actor)
        with self.assertRaises(ProviderError):
            permit_study.complete(spec, Mock(side_effect=ProviderError("down")), grant.resolve, Mock())
        fail = spec.path(0).read_bytes()
        malformed = Mock(return_value=Output("{", 1, 4096, "length"))
        permit_study.complete(spec, malformed, grant.resolve, Mock())
        self.assertEqual((spec.path(0).read_bytes(), malformed.call_count), (fail, 209))
        data = permit_study.analyze(spec)
        self.assertEqual(data["results"], {})
        self.assertEqual(data["coverage"], {"malformed": 209, "provider_error": 1})
        p = spec.root / permit_study.FILE
        data = json.loads(p.read_bytes())
        data["manifest"]["per_call"] = 100
        p.write_text(encode(data))
        with self.assertRaisesRegex(ValueError, "changed"):
            permit_study.load(spec.root)
