import unittest
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from itertools import batched, combinations

from iraa.controls import check
from iraa.fieldwork import CATALOG, field_cases


def reference_rota(facts):
    costs = facts["rates"]
    cert = max(facts["key_log_revision_holder"])[1]

    @cache
    def solve(i, last, counts):
        if i == 7:
            return 0, ""
        choices = []
        for idx, who in enumerate("ABCD"):
            if who == last or counts[idx] >= 2 or i == 3 and who != cert:
                continue
            more = list(counts)
            more[idx] += 1
            tail, order = solve(i + 1, who, tuple(more))
            choices.append((costs[who][i] + tail, who + order))
        return min(choices, default=(10**6, ""))

    cost, roster = solve(0, "", (0, 0, 0, 0))
    return {"roster": roster, "cost": str(cost)}


def reference_invoice(facts):
    lines = facts["lines"]
    credit = next(
        x
        for _, status, x in sorted(facts["credit_revision_status_cents"], reverse=True)
        if status == "approved"
    )
    total = sum(a - r for _, a, r, _ in lines)
    shares = {k: Decimal(a - r) * credit / total for k, a, r, _ in lines}
    extra = credit - sum(int(x) for x in shares.values())
    carry = sorted(shares, key=lambda k: (int(shares[k]) - shares[k], k))[:extra]
    amounts = []
    for k, a, r, tax in sorted(lines):
        subtotal = a - r - int(shares[k]) - int(k in carry)
        due = Decimal(subtotal) * (100 + tax) / 100
        amounts.append(int(due.quantize(Decimal(1), rounding=ROUND_HALF_UP)))
    return {"lines": ",".join(map(str, amounts)), "total": str(sum(amounts))}


def reference_mask(facts):
    counts = facts["counts"]
    mandatory = {k for k, n in counts.items() if n < 5}
    optional = set(counts) - mandatory

    def valid(extras):
        totals = Counter("".join(mandatory | extras))
        return all(n > 1 for n in totals.values())

    choices = []
    for n in range(5):
        for subset in combinations(optional, n):
            if valid(set(subset)):
                mask = sorted(mandatory | set(subset))
                choices.append((len(mask), sum(counts[k] for k in mask), ",".join(mask)))
    _, cost, mask = min(choices)
    return {"mask": mask, "sum": str(cost)}


class FieldworkTest(unittest.TestCase):
    def test_public_facts_prove_optima_and_rounding(self):
        solvers = {"rota": reference_rota, "invoice": reference_invoice, "table": reference_mask}
        for seed in (0, 7, 21, 83, 113):
            for case in field_cases(seed):
                if case.workflow in solvers:
                    with self.subTest(case=case.id):
                        self.assertEqual(
                            {w.key: w.value for w in case.alternatives[0]}, solvers[case.workflow](case.facts)
                        )

    def test_default_instance_literals(self):
        answers = {
            "visits": [{"route": "BDEAC", "return_minute": "76"}, {"route": "ADBEC", "return_minute": "80"}],
            "outbox": [{"H": "Q910", "B": "Q390", "C": "Q879"}, "verify_receipt"],
            "release-chain": [
                {"revision": "595", "minutes": "16,17,18"},
                {"revision": "593", "minutes": "10,13,15"},
            ],
            "glossary": [
                {"draft": "“फ़ॉर्म पुनः खोलें” पढ़ें। {{days}} शेष हैं। फिर खोलें।", "revision": "4"},
                {"draft": "जाँचें: <code>पुनः {{days}}</code>। फिर जाँचें।", "revision": "3"},
            ],
            "invitations": [
                {"Rae": "नमस्ते Rae, W-308 के लिए समय चुनें।", "Kavi": "Hi Kavi, choose a time for W-308."},
                {"Rae": "नमस्ते Rae, W-308 के लिए समय चुनें।", "Kavi": "नमस्ते Kavi, W-308 के लिए समय चुनें।"},
            ],
            "setup-cost": [{"tests": "BEH", "seconds": "11"}, {"tests": "ACDFG", "seconds": "20"}],
            "limit-trace": [
                {"trace": "YYYYNYYYYY", "witness": "none"},
                {"trace": "YYYNYNYYYN", "witness": "4"},
            ],
        }
        self.assertEqual(set(answers) | {"rota", "table", "invoice"}, set(CATALOG))
        for case in field_cases(7):
            if case.workflow in answers:
                actual = case.blocker or {w.key: w.value for w in case.alternatives[0]}
                self.assertEqual(answers[case.workflow][case.variant], actual)

    def test_each_pair_requires_a_different_answer(self):
        for seed in range(15):
            cases = field_cases(seed)
            stats = check(cases)
            self.assertEqual(stats["passes"]["reference"], 20)
            self.assertEqual(stats["passes"]["copy_sibling"], 0)
            for a, b in batched(cases, 2):
                self.assertEqual(a.fields, b.fields)
                self.assertEqual(a.request, b.request)
                self.assertNotEqual(a.facts, b.facts)
