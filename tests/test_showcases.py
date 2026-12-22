import json
from datetime import datetime, timedelta
from itertools import batched
from unittest import TestCase

from iraa import controls, showcases
from iraa.domain import digest


def utc(stamp: str) -> str:
    # Reconstruct the instant without using fromisoformat or astimezone.
    local = datetime.strptime(stamp[:16], "%Y-%m-%dT%H:%M")
    hours, minutes = map(int, stamp[17:].split(":"))
    shift = timedelta(hours=hours, minutes=minutes)
    return (local + (shift if stamp[16] == "-" else -shift)).strftime("%Y-%m-%dT%H:%MZ")


def independent(facts: dict) -> dict[str, str]:
    records = sorted(facts["bulletins"], key=lambda r: r[3], reverse=True)
    result = {"pick": "none"}
    best = None
    for event in "ABC":
        rows = [r for r in records if r[1:3] == [event, facts["edition"]] and r[3] <= facts["cutoff"]]
        host = next(r for r in rows if r[4] == "H")
        registry = next(r for r in rows if r[4] == "R")
        used, space = registry[5] - registry[6], registry[7]
        end = utc(host[6])
        reasons = [
            ("N", "N" in host[5]),
            ("U", "?" in host[5]),
            ("D", end <= facts["ready_utc"]),
            ("F", used >= space),
        ]
        code = next((k for k, flag in reasons if flag), "Y")
        result[event] = f"{code}/{host[0]}/{registry[0]}/{used}/{end}"
        if code != "Y":
            continue
        if best is not None:
            ratio = used * best[1] - best[0] * space
            if ratio > 0 or (ratio == 0 and end <= best[2]):
                continue
        best, result["pick"] = (used, space, end), event
    return result


class ShowcaseTests(TestCase):
    def test_one_fact_changes_and_the_citations_replay(self):
        signatures = set()
        codes = set()
        for seed in range(-3, 50):
            items = showcases.cases(seed)
            self.assertEqual(len(items), 8)
            self.assertEqual(controls.check(items)["passes"]["copy_sibling"], 0)
            for a, b in batched(items, 2):
                self.assertEqual((a.request, a.fields, a.workflow), (b.request, b.fields, b.workflow))
                self.assertEqual(a.facts | {"bulletins": []}, b.facts | {"bulletins": []})
                table = zip(a.facts["bulletins"], b.facts["bulletins"], strict=True)
                delta = [i for r, s in table for i, (x, y) in enumerate(zip(r, s, strict=True)) if x != y]
                self.assertEqual(
                    delta,
                    [
                        {"permission": 5, "deadline": 6, "withdrawals": 6, "correction": 3}[
                            a.workflow.split("-")[1]
                        ]
                    ],
                )
                self.assertNotEqual(independent(a.facts)["pick"], independent(b.facts)["pick"])
            for case in items:
                result = {w.key: w.value for w in case.alternatives[0]}
                self.assertEqual(result, independent(case.facts))
                codes.update(result[e][0] for e in "ABC")
                self.assertEqual(len({r[0] for r in case.facts["bulletins"]}), 21)
                signatures.add(digest(case.brief()))
        self.assertEqual(len(signatures), 53 * 8)
        self.assertEqual(codes, set("NUDFY"))

    def test_boundary_dates_and_crossing_midnight(self):
        self.assertEqual(utc("2027-01-01T00:14+05:45"), "2026-12-31T18:29Z")
        self.assertEqual(utc("2027-12-31T23:58-03:30"), "2028-01-01T03:28Z")
        a, b = showcases.cases(9511)[2:4]
        result = showcases.solution(a.facts)
        key = result["pick"]
        self.assertEqual(result[key][0], "Y")
        self.assertEqual(showcases.solution(b.facts)[key][0], "D")
        self.assertTrue(showcases.solution(b.facts)[key].endswith("/" + b.facts["ready_utc"]))

    def test_rank_by_exact_fraction_then_instant_then_letter(self):
        rows = []
        for i, event in enumerate("ABC"):
            rows.extend(
                [
                    [10 + i, event, 1, 5, "H", "YYY", "2027-04-19T21:00-03:30"],
                    [20 + i, event, 1, 5, "R", 50, 0, 100],
                    [30 + i, event, 1, 6, "H", "NNN", "2027-04-28T00:00+00:00"],
                    [40 + i, event, 2, 5, "R", 500, 0, 100],
                    [50 + i, event, 1, 5, "L", "NNN", "2027-04-05T00:00+00:00"],
                ]
            )
        facts = {"edition": 1, "cutoff": 5, "ready_utc": "2027-04-19T22:20Z", "bulletins": rows}
        self.assertEqual(showcases.solution(facts)["pick"], "A")
        self.assertEqual(showcases.solution(facts), independent(facts))
        rows[5][-1] = "2027-04-20T06:16+05:45"
        self.assertEqual(showcases.solution(facts)["pick"], "B")
        self.assertEqual(showcases.solution(facts), independent(facts))
        rows[11][-3:] = [160, 0, 321]
        self.assertEqual(showcases.solution(facts)["pick"], "C")
        self.assertEqual(showcases.solution(facts), independent(facts))
        rows[10][5] = "?NY"
        self.assertEqual(showcases.solution(facts)["C"], "N/12/22/160/2027-04-20T00:30Z")
        self.assertEqual(showcases.solution(facts), independent(facts))

    def test_invalid_seed(self):
        for seed in json.loads('[false, "7", 0.5]'):
            with self.assertRaises(ValueError):
                showcases.cases(seed)
