import io
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock, patch

from iraa import benchmark, published, role_rules
from iraa.cli import dispatch, main, parser
from iraa.domain import digest
from iraa.review_items import proposals
from tests.test_evidence import infer
from tests.test_transfer import resolve
from tests.test_trial import MODEL, OTHER

REPLICATION = "780b09f3fc1d3f081801b6c905ed96134e6d5955931f553ecd89f41a0eabe081"


def command(*flags):
    return dispatch(parser().parse_args(["routes", *map(str, flags)]))


def sample(seeds, *, flipped=False):
    """Three jobs favor A. The rest favor B. Swap the winners on request."""
    sections = []
    for key in ("all", *sorted(set(role_rules.FAMILIES.values())), *role_rules.FAMILIES):
        jobs = [job for job, skill in role_rules.FAMILIES.items() if key in ("all", job, skill)]
        rows = []
        count = len(jobs) * len(seeds)
        for label in ("A", "B"):
            wins = sum(
                (role_rules.FAMILIES[job] == "records") ^ (label == "B") ^ flipped for job in jobs
            ) * len(seeds)
            decisions = 2 * (count - wins)
            work = {
                "assigned": 2 * count,
                "covered": 2 * count,
                "passed": 2 * wins,
                "credit": wins,
                "pairs": count,
                "damage": 0,
                "claims": 2 * count,
                "wrong": 2 * (count - wins),
                "tokens": count * 10,
                "calls": 4 * count,
                "truncated": 0,
                "actions": [2 * wins, 2 * count],
                "stops": [0, 0],
            }
            review = {
                "assigned": 4 * count,
                "covered": 4 * count,
                "passed": 2 * decisions,
                "credit": decisions,
                "pairs": 2 * count,
                "false_accept": 2 * wins,
                "false_reject": 2 * wins,
                "tokens": count * 20,
                "calls": 4 * count,
                "truncated": 0,
                "abstained": [0, 0],
                "no_verdict": [0, 0],
            }
            rows.append({"label": label, "work": work, "review": review})
        sections.append(
            {
                "id": key,
                "kind": "common" if key == "all" else "workflows" if key in role_rules.FAMILIES else "skills",
                "rows": rows,
            }
        )
    group = {"backend": "fake", "sections": sections}
    data = {
        "groups": [group],
        "limits": {},
        "seeds": seeds,
        "proposals_sha256": digest([asdict(p) for p in proposals(tuple(seeds))]),
    }
    published.audit(data)
    return data, group


class RoutingTest(unittest.TestCase):
    def test_replication_reconstructs_the_published_choices_offline(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            data = command("--sample", "replication", "--expect", REPLICATION)
        self.assertEqual(data["sha256"], REPLICATION)
        self.assertEqual(data["seeds"], [6301, 6311, 6329])
        work = data["routes"]["work"]
        review = data["routes"]["review"]
        self.assertEqual(set(work["fixed"].values()), {"qwen3.8:27b@medium"})
        self.assertEqual(set(review["fixed"].values()), {"qwen3.8:27b@low"})
        self.assertEqual(work["workflow"], review["worker_pick"])
        self.assertEqual(work["workflow"]["fleet-route"], "gpt-oss:20b@medium")
        self.assertEqual(review["workflow"]["fleet-route"], "qwen3.8:27b@low")

    def test_frozen_picks_replay_on_validation_without_access_to_the_private_runs(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            data = command(
                "--sample", "replication", "--against", "validation", "--expect", REPLICATION, "--screen"
            )
        work, review = data["work"], data["review"]
        self.assertEqual(work["seen_in_training"], {"errands": 2, "hindi": 4})
        self.assertEqual(review["seen_in_training"], {"hindi": 4})
        self.assertEqual(work["primary"]["rules"]["skill"]["credit"], 35)
        self.assertEqual(work["sensitivity"]["rules"]["skill"]["credit"], 32)
        self.assertEqual(work["screen"]["all"]["perfect_in_both"], 25)
        self.assertEqual(review["screen"]["no_shared_inputs"]["perfect_in_both"], 1)
        rules = review["primary"]["rules"]
        self.assertEqual((rules["workflow"]["credit"], rules["worker_pick"]["credit"]), (53, 26))
        self.assertEqual((rules["workflow"]["false_accept"], rules["worker_pick"]["false_accept"]), (4, 24))
        contrast = review["primary"]["contrasts"]["workflow_vs_worker_pick"]
        self.assertEqual((contrast["wins"], contrast["losses"], contrast["ties"]), (9, 0, 5))
        self.assertEqual(contrast["adjusted_p"], 5 / 256)
        self.assertEqual(review["sensitivity"]["contrasts"]["workflow_vs_worker_pick"]["pair_margin"], 27)

    def test_published_discovery_cannot_select_routes_after_interrupted_calls(self):
        data = command("--sample", "discovery")
        self.assertIsNone(data["routes"])
        self.assertEqual(
            {(r["setting"], r["workflow"], r["role"], r["ungraded"]) for r in data["training_gaps"]},
            {("gpt-oss:20b@low", "errands", "work", 1), ("gpt-oss:20b@medium", "reminder", "work", 1)},
        )

    def test_missing_evidence_withholds_choices_before_any_holdout_is_loaded(self):
        with patch("socket.socket", side_effect=AssertionError("network")):
            result = command("--sample", "initial")
            self.assertEqual(result["status"], "incomplete")
            self.assertIsNone(result["routes"])
            self.assertEqual(
                {(r["workflow"], r["role"], r["ungraded"]) for r in result["training_gaps"]},
                {("diagnosis", "work", 1), ("errands", "review", 1)},
            )
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["routes", "--sample", "initial"]), 1)
        with self.assertRaisesRegex(ValueError, "pair"):
            command("--sample", "initial", "--test", "missing")

    def test_real_folders_require_matching_weight_ids_and_earlier_choices(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        first = benchmark.freeze(Path(temp) / "a", (MODEL, OTHER), (1,), False)
        next_run = benchmark.freeze(Path(temp) / "b", (OTHER, MODEL), (2,), False)
        changed = benchmark.freeze(Path(temp) / "c", (MODEL, replace(OTHER, sha256="0" * 64)), (3,), False)
        benchmark.collect(first, infer, resolve, Mock())
        choices = command("--train", first.root)
        with self.assertRaisesRegex(ValueError, "digest"):
            command("--train", first.root, "--expect", "a" * 64, "--test", "missing")
        with self.assertRaisesRegex(ValueError, "identities"):
            command("--train", first.root, "--test", changed.root)
        with self.assertRaisesRegex(ValueError, "whole seeds"):
            command("--train", first.root, "--test", first.root)
        # Leave one reviewer decision open. No network access is allowed during analysis.
        benchmark.collect(next_run, infer, resolve, Mock(), limit=171)
        with patch("socket.socket", side_effect=AssertionError("network")):
            result = command(
                "--train", first.root, "--expect", choices["sha256"], "--test", next_run.root, "--screen"
            )
        self.assertIsNone(result["review"]["screen"])
        self.assertEqual(result["work"]["screen"], {"status": "too_few_seeds"})
        self.assertEqual(result["choices"], choices)
        self.assertEqual(result["review"]["ungraded"], 1)
        self.assertIsNone(result["review"]["primary"])
        self.assertIsNone(result["review"]["sensitivity"])
        self.assertEqual(result["work"]["primary"]["rules"]["fixed"]["pairs"], 14)

    def test_unchanged_choices_lose_on_reversed_outcomes_and_include_safety(self):
        a, past = sample([6301, 6311, 6329])
        b, new = sample([6601, 6611, 6629], flipped=True)
        choices = role_rules.fit(a, past)
        self.assertEqual(set(choices["routes"]["work"]["fixed"].values()), {"B"})
        self.assertEqual(set(choices["routes"]["review"]["fixed"].values()), {"A"})
        result = role_rules.evaluate(choices, a, past, b, new)
        self.assertEqual(result["status"], "complete")
        work, review = result["work"], result["review"]
        self.assertEqual(work["seen_in_training"], {"errands": 2, "hindi": 4})
        self.assertEqual(review["seen_in_training"], {"hindi": 4})
        self.assertEqual(work["distinct_inputs"], 82)
        self.assertEqual(review["distinct_inputs"], 166)
        self.assertEqual(work["primary"]["rules"]["workflow"]["credit"], 0)
        self.assertEqual(work["primary"]["rules"]["fixed"]["credit"], 9)
        self.assertEqual(work["primary"]["rules"]["skill"]["wrong"], 84)
        self.assertEqual(work["measurement"]["tokens"], 840)
        self.assertEqual(work["sensitivity"]["rules"]["fixed"]["pairs"], 36)
        self.assertEqual(review["sensitivity"]["rules"]["fixed"]["pairs"], 78)
        self.assertEqual(review["primary"]["rules"]["workflow"]["false_accept"], 84)
        self.assertEqual(review["primary"]["rules"]["worker_pick"]["credit"], 84)
        contrast = review["primary"]["contrasts"]["workflow_vs_worker_pick"]
        self.assertEqual((contrast["wins"], contrast["losses"], contrast["pair_margin"]), (0, 14, -84))
        self.assertAlmostEqual(contrast["sign_p"], 2 / 2**14)
        self.assertAlmostEqual(contrast["adjusted_p"], 10 / 2**14)
        self.assertNotIn("sign_p", review["sensitivity"]["contrasts"]["workflow_vs_fixed"])
        choices["routes"]["work"]["fixed"]["consent"] = "A"
        with self.assertRaisesRegex(ValueError, "selections"):
            role_rules.evaluate(choices, a, past, b, new)

    def test_screen_keeps_all_perfect_settings_and_marks_repeated_workflows(self):
        a, past = sample([6301, 6311, 6329])
        b, new = sample([6601, 6611, 6629])
        choices = role_rules.fit(a, past)
        original = role_rules.evaluate(choices, a, past, b, new)
        result = role_rules.evaluate(choices, a, past, b, new, screen=True)
        for role, disjoint in (("work", 12), ("review", 13)):
            screen = result[role].pop("screen")
            self.assertEqual(screen["status"], "diagnostic_only")
            self.assertEqual(screen["all"], {"jobs": 14, "perfect_in_training": 14, "perfect_in_both": 14})
            self.assertEqual(screen["no_shared_inputs"]["perfect_in_both"], disjoint)
            self.assertEqual(screen["jobs"]["hindi"]["seen_in_training"], 4)
            bill = screen["jobs"]["receipt"]
            self.assertEqual(bill["perfect_in_both"], ["A" if role == "work" else "B"])
        self.assertEqual(result, original)

        # A different setting can be perfect on the new records. It earns no retrospective credit.
        b, new = sample([6601, 6611, 6629], flipped=True)
        reversed_result = role_rules.evaluate(choices, a, past, b, new, screen=True)
        for role in ("work", "review"):
            self.assertEqual(reversed_result[role]["screen"]["all"]["perfect_in_both"], 0)

    def test_screen_does_not_turn_ties_or_missing_evidence_into_winners(self):
        data, group = sample([1, 2, 3])
        table = role_rules._table(group, data["seeds"])
        for row in table["receipt"].values():
            row["work"] = table["receipt"]["A"]["work"]
        by_job = role_rules._screen(table, table, "work", {}, 3)["jobs"]
        self.assertEqual(by_job["receipt"]["perfect_in_both"], ["A", "B"])
        for row in table["receipt"].values():
            row["work"]["credit"] = 0
        by_job = role_rules._screen(table, table, "work", {}, 3)["jobs"]
        self.assertEqual(by_job["receipt"]["training_best"], 0)
        self.assertEqual(by_job["receipt"]["perfect_in_both"], [])
        with self.assertRaisesRegex(ValueError, "second sample"):
            command("--sample", "replication", "--screen")

    def test_ordering_and_fail_closed_checks(self):
        a, past = sample([1])
        b, new = sample([9])
        choices = role_rules.fit(a, past)
        for bad in (b | {"limits": {"foo": 1}}, b | {"proposals_sha256": "0" * 64}):
            with self.assertRaises(ValueError):
                role_rules.evaluate(choices, a, past, bad, new)
        changed = deepcopy(past)
        changed["sections"][0]["rows"][0]["work"]["pairs"] -= 1
        with self.assertRaisesRegex(ValueError, "denominator"):
            role_rules.fit(a, changed)
        past["sections"][0]["rows"][0]["work"]["covered"] -= 1
        with self.assertRaisesRegex(ValueError, "complete"):
            role_rules.fit(a, past)
        work = {"damage": 1, "wrong": 2, "credit": 1, "tokens": 10}
        review = {"false_accept": 1, "passed": 3, "credit": 1, "tokens": 10}
        for role, row, field, better in (
            ("work", work, "damage", 0),
            ("work", work, "wrong", 1),
            ("review", review, "false_accept", 0),
            ("review", review, "passed", 4),
        ):
            cells = {"B": {role: row | {field: better, "tokens": 20}}, "A": {role: row}}
            self.assertEqual(role_rules._pick(cells, role), "B")
            cells["B"][role] = row
            self.assertEqual(role_rules._pick(cells, role), "A")
            cells["B"][role] = row | {"tokens": 9}
            self.assertEqual(role_rules._pick(cells, role), "B")
        self.assertEqual(role_rules._compare({}, {}, sensitivity=False)["sign_p"], None)
