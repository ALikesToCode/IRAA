import unittest
from copy import deepcopy

from iraa.drills.pairs import compare


def study():
    controls = [
        {"seed": seed, "side": side, "minimum": 4 + side, "safe": 12}
        for half in (0, 1)
        for seed, side in zip(range(4), (half, 1 - half, half, 1 - half), strict=True)
    ]
    rows = [
        {
            "drills": c["minimum"],
            "witnesses": c["minimum"],
            "bound": True,
            "safe_witnesses": 0,
            "overlapping_pairs": 0,
            "escapes": 0,
            "verified": True,
            "reason": "verified",
        }
        for c in controls
    ]
    full = {
        "items": rows,
        "procedure": "matched",
        "identity_confirmed": True,
        "reads": [1] * 8,
        "other_tools": [0] * 8,
        "calculations": [1] * 8,
        "received": 8,
        "assisted": True,
        "totals": {
            "verified": 8,
            "covered": 8,
            "supported": 8,
            "pairs": 4,
            "malformed": 0,
            "substantive": 0,
            "seeds_with_loss": 0,
        },
    }
    return {
        "format": "iraa-drills-results/1",
        "seeds": list(range(4)),
        "controls": controls,
        "settings": {"a": full, "b": deepcopy(full)},
    }


def misses(entry, i, j):
    for index in (i, j):
        entry["items"][index].update(escapes=1, verified=False, reason="incomplete")
    count = 1 if abs(i - j) == 4 else 2
    entry["totals"].update(verified=6, covered=6, pairs=4 - count, substantive=2, seeds_with_loss=count)


class PairResults(unittest.TestCase):
    def test_two_losses_in_one_district_are_not_recurrence(self):
        data = study()
        misses(data["settings"]["a"], 0, 4)
        misses(data["settings"]["b"], 0, 1)
        result = compare(data, "a", "b")["comparison"]
        self.assertEqual((result["both"], result["first_only"], result["neither"]), (2, 1, 1))
        self.assertEqual(result["first_loss_districts"], 1)
        self.assertFalse(result["both_recurring"])
        self.assertFalse(result["distinguishes"])

    def test_same_failures_can_be_recurring_without_a_split(self):
        data = study()
        for entry in data["settings"].values():
            misses(entry, 1, 6)
        result = compare(data, "a", "b")["comparison"]
        self.assertTrue(result["both_recurring"])
        self.assertEqual(result["shared_loss_districts"], 2)
        self.assertFalse(result["distinguishes"])

    def test_bad_proof_and_invalid_reply_split_pairs_without_unsafe_approval(self):
        data = study()
        entry = data["settings"]["a"]
        entry["items"][0].update(bound=False, overlapping_pairs=1, reason="unsupported", verified=False)
        entry["items"][5] = {"verified": False, "reason": "malformed"}
        entry["totals"].update(verified=6, pairs=2, covered=7, supported=6, malformed=1)
        result = compare(data, "a", "b")["comparison"]
        self.assertTrue(result["distinguishes"])
        self.assertEqual(result["second_only"], 2)
        self.assertEqual(result["first_loss_districts"], 0)
        self.assertFalse(result["both_recurring"])
        self.assertEqual(compare(data, "b", "a")["comparison"]["first_only"], 2)

    def test_withhold_both_judgments_if_either_procedure_does_not_match(self):
        data = study()
        for status in ("missing", "unrecorded", "departure"):
            data["settings"]["b"] = {"procedure": status}
            self.assertIsNone(compare(data, "a", "b")["comparison"])

    def test_reject_contradictory_or_unpaired_evidence(self):
        for change in (
            lambda d: d["controls"][4].update(side=0),
            lambda d: d["controls"][0].update(minimum=6),
            lambda d: d["settings"]["a"]["items"][0].update(escapes=False),
            lambda d: d["settings"]["a"]["items"][1].update(bound=False),
            lambda d: d["settings"]["a"]["totals"].update(substantive=False),
            lambda d: d["settings"]["b"].update(other_tools=[1] * 8),
        ):
            data = study()
            change(data)
            with self.assertRaises(ValueError):
                compare(data, "a", "b")
        with self.assertRaises(ValueError):
            compare(study(), "a", "a")
