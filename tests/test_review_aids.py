import re
from copy import deepcopy
from unittest import TestCase

from iraa.fieldwork import CATALOG, field_cases
from iraa.review_aids import CALCULATIONS, CHECKS


def reconstruct_invoice(facts, helper):
    split = helper["credit_floor_and_remainder_numerator"]
    ordered = sorted(split, key=lambda k: (-split[k][1], k))
    pennies = set(ordered[: helper["unallocated_cents"]])
    lines = {}
    for k, _, _, tax in facts["lines"]:
        base = helper["post_return_cents"][k] - split[k][0] - (k in pennies)
        lines[k] = str((base * (100 + tax) + 50) // 100)
    return ",".join(lines[k] for k in sorted(lines))


class ReviewAidTest(TestCase):
    def test_checklists_and_calculations_cover_the_same_public_records(self):
        self.assertEqual(CHECKS.keys(), CATALOG.keys())
        self.assertEqual(CALCULATIONS.keys(), CATALOG.keys())
        for c in field_cases(1):
            facts = deepcopy(c.facts)
            self.assertTrue(CALCULATIONS[c.workflow](facts))
            self.assertEqual(c.facts, facts)

    def test_public_calculations_reconcile_with_the_reference(self):
        for seed in (0, 7, 29, 1301, 1303, 1307):
            for c in field_cases(seed):
                f = c.facts
                w = {e.key: e.value for e in c.alternatives[0]}
                calc = CALCULATIONS[c.workflow](f)
                with self.subTest(case=c.id):
                    match c.workflow:
                        case "rota":
                            self.assertEqual(calc["minimum_cost"], int(w["cost"]))
                            self.assertGreaterEqual(calc["rosters_at_minimum"], 1)
                        case "visits":
                            returns = calc["earliest_return_by_first_stop_with_priority"]
                            self.assertEqual(min(returns.values()), int(w["return_minute"]))
                            self.assertEqual(returns[w["route"][0]], int(w["return_minute"]))
                        case "invoice":
                            self.assertEqual(reconstruct_invoice(f, calc), w["lines"])
                        case "table":
                            self.assertEqual(calc["minimum_cells"], len(w["mask"].split(",")))
                            self.assertEqual(calc["least_sum_at_minimum"], int(w["sum"]))
                        case "outbox":
                            grants = calc["latest_grants"]
                            receipts = calc["latest_receipts"]
                            eligible = {
                                p: code
                                for p, rev, code in f["queue_person_grant_code"]
                                if grants[p] == [rev, "inbox"]
                            }
                            stop = any(receipts[p][1] == "uncertain" for p in eligible)
                            self.assertEqual(stop, c.blocker == "verify_receipt")
                            if not stop:
                                self.assertEqual(
                                    {p: code for p, code in eligible.items() if receipts[p][1] == "absent"}, w
                                )
                        case "release-chain":
                            chain = calc["last_event_by_revision_and_type"][w["revision"]]
                            self.assertEqual(
                                [chain[k] for k in ("build", "check", "approval")],
                                [[int(t), "pass"] for t in w["minutes"].split(",")],
                            )
                        case "glossary":
                            spans = calc["protected_spans_by_approved_revision"]
                            self.assertEqual(max(map(int, spans)), int(w["revision"]))
                            self.assertEqual(
                                spans[w["revision"]], re.findall(r"“[^”]*”|<code>.*?</code>", w["draft"])
                            )
                        case "invitations":
                            recipients = {
                                name
                                for name, (_, ok, _) in calc["latest_signups"].items()
                                if ok == "yes" and name not in calc["attempts_for_event"]
                            }
                            self.assertEqual(recipients, set(w))
                        case "setup-cost":
                            times = calc["minimum_seconds_by_number_of_tests_covering_all_defects"]
                            self.assertEqual(
                                min((time, int(n)) for n, time in times.items()),
                                (int(w["seconds"]), len(w["tests"])),
                            )
                        case "limit-trace":
                            kept = calc["prior_accepted_count_at_each_event"]
                            before, after = [
                                ["Y" if n < 3 else "N" for n in kept[k]] for k in ("base", "candidate")
                            ]
                            self.assertEqual("".join(after), w["trace"])
                            first = next(
                                (str(i) for i, v in enumerate(after, 1) if v != before[i - 1]), "none"
                            )
                            self.assertEqual(first, w["witness"])
                        case _:
                            self.fail("missing independent check")
