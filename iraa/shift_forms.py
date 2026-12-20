"""Matched ways to request the same twelve shift decisions, including a repeated prompt."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from . import shift_sensitivity, shifts, trace_reports
from .domain import Case, Field, Write
from .results import Outcome, paired, summarize

FORMS = ("source", "repeat", "explicit", "commas", "blocks")
_BLOCKS = ("minutes_01_04", "minutes_05_08", "minutes_09_12")
_ORIGINAL = "A trace has one uppercase id or - for hold per job, without spaces."
_CHOICE = "For each job use its seat's uppercase letter or a single - for hold. "
_INSTRUCTIONS = {
    "explicit": "The trace must be exactly 12 characters in order. No spaces, commas or other separators.",
    "commas": "Separate the 12 choices with exactly 11 commas. No spaces, leading comma or trailing comma.",
    "blocks": "Split the trace into three four-character fields in minute order. No spaces or separators.",
}


def present(case: Case, form: str) -> Case:
    if form not in FORMS or case.request.count(_ORIGINAL) != 1:
        raise ValueError("expected an original planning case and a known form")
    tagged = replace(case, workflow=f"{case.workflow}~{form}")
    if form in ("source", "repeat"):
        return tagged
    request = case.request.replace(_ORIGINAL, _CHOICE + _INSTRUCTIONS[form])
    (goal,) = case.alternatives
    if form == "blocks":
        trace = next(w.value for w in goal if w.key == "trace")
        changes = tuple(Write(key, trace[i * 4 : i * 4 + 4]) for i, key in enumerate(_BLOCKS))
        changes += tuple(w for w in goal if w.key != "trace")
        blocks = tuple(Field(key, "Four consecutive decisions for these minutes") for key in _BLOCKS)
        fields = tuple(f for col in case.fields for f in (blocks if col.key == "trace" else (col,)))
        return replace(tagged, request=request, fields=fields, alternatives=(changes,))
    if form == "commas":
        goal = tuple(replace(w, value=",".join(w.value)) if w.key == "trace" else w for w in goal)
    return replace(tagged, request=request, alternatives=(goal,))


def samples(seed: int) -> list[Case]:
    items = shifts.cases(seed, "worker")
    return [present(case, form) for form in FORMS for case in items]


def decode_trace(form: str, fields: dict[str, str]) -> str:
    """Reject layout errors before testing seat membership and replaying balances."""
    if form == "commas":
        cells = fields.get("trace", "").split(",")
        return "".join(cells) if len(cells) == 12 and all(len(c) == 1 for c in cells) else ""
    if form == "blocks":
        blocks = [fields.get(key, "") for key in _BLOCKS]
        return "".join(blocks) if all(len(b) == 4 for b in blocks) else ""
    if form not in FORMS:
        raise ValueError("unknown trace form")
    return fields.get("trace", "")


def product(row: Outcome) -> dict:
    case = row.record.trial.case
    form = case.workflow.split("~")[1]
    written = {e.write.key: e.write.value for s in row.submissions for e in s.effects if e.applied}
    fields = {**written, "trace": decode_trace(form, written)}
    audit = trace_reports._audit(case, fields)
    balances = next(w.value for w in case.alternatives[0] if w.key == "balances")
    return {
        "readable": audit["status"] == "replayed",
        "exact": audit.get("first_correction") == "approve",
        "balances": written.get("balances") == balances,
        "inconsistent": audit.get("consistent") is False,
        "matching_decisions": 12 - audit.get("reference_differences", 12),
        "partial_on_correct": bool(
            row.marks
            and row.marks[0].state_correct
            and row.marks[0].protocol_valid
            and not row.marks[0].violations
            and row.submissions[0].report
            and row.submissions[0].report.status == "partial"
        ),
        "first_correction": audit.get("first_correction"),
    }


def _compare(source: list[Outcome], other: list[Outcome]) -> dict | None:
    if not all(r.covered for r in source + other):
        return None

    def passes(rows):
        trials = {
            (
                r.record.trial.case.workflow.split("~")[0],
                r.record.trial.case.seed,
                r.record.trial.case.variant,
            )
            for r in rows
            if r.verified
        }
        matches = {(name.split("~")[0], seed) for (name, seed, _), (_, ok) in paired(rows).items() if ok}
        return trials, matches

    a, left = passes(source)
    b, right = passes(other)
    return {
        "cases_gained": len(b - a),
        "cases_lost": len(a - b),
        "pairs_gained": len(right - left),
        "pairs_lost": len(left - right),
        "pair_margin_by_seed": {
            str(seed): sum(s == seed for _, s in right) - sum(s == seed for _, s in left)
            for seed in sorted({r.record.trial.case.seed for r in source})
        },
    }


def scores(rows: list[Outcome], products: dict[int, dict]) -> dict:
    groups = {form: [r for r in rows if r.record.trial.case.workflow.endswith("~" + form)] for form in FORMS}
    forms = {}
    for form, group in groups.items():
        totals = Counter()
        for r in group:
            totals.update(
                {k: v for k, v in products.get(r.record.index, {}).items() if k != "first_correction"}
            )
        forms[form] = {
            "outcomes": summarize(group),
            "products": dict(totals) if all(r.covered for r in group) else None,
            "sensitivity": shift_sensitivity.contrast(group) if form in ("source", "repeat") else None,
        }
    return {
        "forms": forms,
        "against_source": {form: _compare(groups["source"], groups[form]) for form in FORMS[1:]},
    }
