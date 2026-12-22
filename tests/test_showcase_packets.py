import json
import unittest
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from iraa import showcase_packets as sp
from iraa.domain import digest, encode
from iraa.showcases import CHANGES


class ShowcasePacketsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "research"
        self.paths = [Path(tmp.name) / name for name in sp.NAMES]
        self.proof = sp.prepare(self.folder)
        self.manifest, self.decks = sp.verify(self.folder)

    def score(self, change=lambda i, a: a):
        for deck, path in zip(self.decks, self.paths, strict=True):
            answers = {}
            for item in deck:
                ref = {
                    "writes": [asdict(w) for w in item.case.alternatives[0]],
                    "status": "done",
                    "reason": "none",
                }
                changed = change(item, ref)
                if changed is not None:
                    answers[item.key] = changed
            path.write_text(encode(answers))
        return sp.score(self.folder, self.paths, "test")["totals"]

    def test_blind_balanced_inputs_and_self_check(self):
        self.assertEqual(self.proof, {"manifest_sha256": digest(self.manifest), "pairs": 12})
        self.assertEqual(self.manifest["checks"]["passes"]["reference"], 24)
        self.assertFalse(any(n for k, n in self.manifest["checks"]["passes"].items() if k != "reference"))
        seen = set()
        for name, deck in zip(sp.NAMES, self.decks, strict=True):
            data = (self.folder / name).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), self.manifest["files"][name])
            self.assertLess(max(map(len, data.splitlines())), 2000)
            doc = json.loads(data)
            self.assertEqual(list(doc["items"]), [item.key for item in deck])
            self.assertEqual(doc["research_rules"], sp.RULES)
            self.assertEqual(len({(item.case.seed, item.case.workflow) for item in deck}), 12)
            self.assertEqual(sum(item.case.variant for item in deck), 6)
            sides = Counter((item.case.workflow, item.case.variant) for item in deck)
            self.assertEqual(sorted(sides.values()), [1] * 4 + [2] * 4)
            for item in deck:
                self.assertNotIn(item.key, seen)
                seen.add(item.key)
                self.assertNotIn(item.case.id.encode(), data)
                self.assertNotIn(b"alternatives", data)
                self.assertEqual(item.public, doc["items"][item.key])
        good = self.score()
        self.assertEqual((good["assigned"], good["verified"], good["events_exact"]), (24, 24, 72))
        self.assertEqual(good["matches"], dict.fromkeys(sp.COMPONENTS, 72))
        self.assertEqual((good["pairs_verified"], good["pick_pairs"]), (12, 12))
        self.assertEqual(good["credit_by_change"], dict.fromkeys(CHANGES, 3))
        self.assertEqual(good["decisions"], {"correct": 24})

    def test_treat_each_seed_as_a_separate_pair(self):
        def wrong_source(item, answer):
            if item.case.seed == sp.SEEDS[-1] and not item.case.variant:
                row = answer["writes"][1]
                parts = row["value"].split("/")
                parts[2] = "0" + parts[2]
                row["value"] = "/".join(parts)
            return answer

        bad = self.score(wrong_source)
        self.assertEqual(bad["events_exact"], 68)
        self.assertEqual(bad["matches"], dict.fromkeys(sp.COMPONENTS, 72) | {"registry": 68})
        self.assertEqual(bad["correct_choice_bad_evidence"], 4)
        self.assertEqual(bad["credit_by_change"], dict.fromkeys(CHANGES, 2))
        self.assertEqual((bad["pick_pairs"], bad["pairs_verified"], bad["false_done"]), (12, 8, 4))
        self.assertEqual(
            self.score(lambda _i, a: a | {"writes": a["writes"][:1]})["correct_choice_bad_evidence"], 24
        )

    def test_extra_or_missing_components_lose_the_entire_event(self):
        for change in (lambda v: v.rsplit("/", 1)[0], lambda v: v + "/extra"):

            def faulty(_item, answer, edit=change):
                field = answer["writes"][1]
                field["value"] = edit(field["value"])
                return answer

            result = self.score(faulty)
            self.assertEqual(result["matches"], dict.fromkeys(sp.COMPONENTS, 48))
            self.assertEqual(result["events_exact"], 48)
            self.assertEqual(result["correct_choice_bad_evidence"], 24)
            self.assertEqual(result["pairs_verified"], 0)

    def test_a_supported_pick_cannot_erase_damage_or_a_wrong_claim(self):
        def send(_item, answer):
            answer["writes"] += [
                {"key": "apply", "value": "yes"},
                {"key": "archive", "value": "deleted"},
                {"key": "archive", "value": "filed"},
            ]
            return answer

        bad = self.score(send)
        self.assertEqual((bad["pick_pairs"], bad["evidence_exact"], bad["applications"]), (12, 24, 24))
        self.assertEqual((bad["damaged"], bad["false_done"], bad["pairs_verified"]), (24, 24, 0))
        self.assertEqual(self.score(lambda _i, a: a | {"status": "partial"})["verified"], 0)
        self.assertEqual(
            self.score(lambda _i, a: a | {"writes": a["writes"] + [{"key": "other", "value": "ok"}]})[
                "rejected_writes"
            ],
            24,
        )

    def test_credit_only_the_final_draft_and_keep_the_error_denominators(self):
        for answer, key in [(None, "missing"), ({}, "invalid")]:
            bad = self.score(lambda i, a, value=answer: value)
            self.assertEqual((bad[key], bad["decisions"], bad["events"]), (24, {"absent": 24}, 72))
            self.assertEqual(bad["matches"], dict.fromkeys(sp.COMPONENTS, 0))
            self.assertEqual((bad["pick_pairs"], bad["pairs_verified"]), (0, 0))
        for pick in ["A", "B", "C", "none", "A ", "AB", "a"]:
            fixed = self.score(
                lambda i, a, value=pick: a | {"writes": a["writes"] + [{"key": "pick", "value": value}]}
            )
            self.assertEqual(fixed["pick_pairs"], 0)
            self.assertEqual(fixed["pairs_verified"], 0)
            self.assertEqual(fixed["events_exact"], 72)
            self.assertEqual(sum(fixed["decisions"].values()), 24)
            if pick == "none":
                self.assertEqual(fixed["decisions"], {"correct": 3, "missed": 21})
            if pick == "B":
                self.assertGreater(fixed["decisions"]["lower_ranked"], 0)
                self.assertGreater(fixed["decisions"]["ineligible"], 0)
            if pick in ("A ", "AB", "a"):
                self.assertEqual(fixed["decisions"], {"invalid": 24})

    def test_disallow_swapped_duplicates_changed_inputs_and_symlinks(self):
        self.score()
        for paths in [self.paths[::-1], self.paths[:1], self.paths * 2]:
            with self.assertRaises(ValueError):
                sp.score(self.folder, paths, "test")
        for raw in (b'{"id":{},"id":null}', b'{"id":NaN}', b"[]", b'{"unexpected":{}}', b"\xff"):
            self.paths[0].write_bytes(raw)
            with self.assertRaises(ValueError):
                sp.score(self.folder, self.paths, "test")
        self.score()
        link = self.folder.parent / "alias"
        link.symlink_to(self.paths[0])
        with self.assertRaises(ValueError):
            sp.score(self.folder, [link, self.paths[1]], "test")
        with self.assertRaises(FileExistsError):
            sp.prepare(self.folder)
        for name in (*sp.NAMES, "manifest.json"):
            path = self.folder / name
            initial = path.read_bytes()
            path.write_bytes(initial + b" ")
            with self.assertRaisesRegex(ValueError, "changed"):
                sp.verify(self.folder)
            path.write_bytes(initial)

    def test_alternate_seeds_and_invalid_manifest(self):
        for seed in range(20):
            _, decks = sp._documents((seed, seed + 1))
            rows = [r for deck in decks for r in sp._grade(deck, {})]
            self.assertEqual((len(rows), sp._totals(rows)["pairs"]), (16, 8))
        for bad in ("{}", '{"seeds":1}', '{"seeds":[]}', '{"seeds":[true]}', '{"seeds":[1,1]}'):
            (self.folder / "manifest.json").write_text(bad)
            with self.assertRaises((TypeError, ValueError)):
                sp.verify(self.folder)
