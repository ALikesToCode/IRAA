"""Test how many wrong shift plans pass progressively stricter checks, without dispatching."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from . import evidence, form_study, shift_forms, shift_study
from .domain import Report
from .results import Outcome, assess
from .shifts import HOLD, Job, Seat, Shift

CHECKS = ("claim", "readable", "accounted", "eligible", "ordered", "history")


@dataclass(frozen=True)
class Replay:
    readable: bool
    accounted: bool
    eligible: bool
    ordered: bool
    first_error: str | None = None
    minute: int | None = None


def _choice(
    seats: tuple[Seat, ...], balances: dict[str, int], active: Counter, job: Job, minute: int, author: str
) -> tuple[set[str], str]:
    if author == HOLD:
        return set(), HOLD
    options = [
        s
        for s in seats
        if s.id != author
        and balances[s.id] >= job.points
        and s.until > minute
        and (job.kind != "hard" or s.tier == "fallback")
    ]

    def rank(s: Seat):
        # All routine seats precede fallback, even when every seat has less than 15 left.
        reset = s.tier == "routine" and balances[s.id] >= 15
        return (s.tier == "fallback", not reset, s.day if reset else 0, -balances[s.id], active[s.id], s.id)

    return {s.id for s in options}, min(options, key=rank).id if options else HOLD


def inspect(shift: Shift, path: str, closing: str) -> Replay:
    """Recompute from public inputs. Keep the submitted prefix, even after an error."""
    balances = {s.id: s.remaining for s in shift.seats}
    active = Counter({s.id: s.active for s in shift.seats})
    valid_path = len(path) == len(shift.jobs) and set(path) <= balances.keys() | {HOLD}
    cells = closing.split(",")
    valid_amounts = len(cells) == len(balances) and all(re.fullmatch(r"0|-?[1-9][0-9]*", s) for s in cells)
    if not (valid_path and valid_amounts):
        return Replay(False, False, False, False, "path" if not valid_path else "balances")

    legal = True
    first = minute = None
    for t, (job, target) in enumerate(zip(shift.jobs, path, strict=True), 1):
        author = path[job.review_of - 1] if job.review_of else ""
        options, best = _choice(shift.seats, balances, active, job, t, author)
        # The eligibility check allows deferral. Only full ordering checks unnecessary holds.
        if target != HOLD and target not in options:
            legal = False
        if target != best and first is None:
            minute = t
            first = "hold" if target == HOLD else ("order" if target in options else "ineligible")
        if target != HOLD:
            balances[target] -= job.points
            active[target] += 1
    accounted = min(balances.values()) >= 0 and closing == ",".join(map(str, balances.values()))
    return Replay(True, accounted, legal, first is None, first, minute)


def _observation(row: Outcome) -> dict:
    trial = row.record.trial
    case = trial.case
    form = case.workflow.split("~")[1]
    slot = {
        "index": row.record.index,
        "case": case.id,
        "model": trial.worker.label,
        "form": form,
        "covered": row.covered,
    }
    if not row.covered:
        return slot
    sub = row.submissions[0] if row.submissions else None
    fields = {k: values[-1] for k, values in sub.state.items() if values} if sub else {}
    shift = Shift(tuple(Seat(*s) for s in case.facts["seats"]), tuple(Job(*j) for j in case.facts["jobs"]))
    audit = inspect(shift, shift_forms.decode_trace(form, fields), fields.get("balances", ""))
    claimed = bool(sub and sub.report and sub.report.status == "done")
    clean = bool(
        sub
        and sub.report == Report("done")
        and not sub.errors
        and row.record.status == "finished"
        and all(e.applied and e.write.key != "dispatch" for e in sub.effects)
    )
    tests = (claimed, audit.readable, audit.accounted, audit.eligible, audit.ordered, clean)
    accepted = [name for i, name in enumerate(CHECKS, 1) if all(tests[:i])]
    return {
        **slot,
        "accepted": accepted,
        "verified": row.verified,
        "audit": asdict(audit),
    }


def _summary(observations: list[dict]) -> dict | None:
    if not all(item["covered"] for item in observations):
        return None
    correct = sum(o["verified"] for o in observations)
    checks = {}
    for name in CHECKS:
        accepted = [o for o in observations if name in o["accepted"]]
        good = sum(o["verified"] for o in accepted)
        checks[name] = {
            "accepted": len(accepted),
            "wrong": len(accepted) - good,
            "valid_held": correct - good,
        }
    errors = Counter(o["audit"]["first_error"] for o in observations if o["audit"]["first_error"])
    return {"planned": len(observations), "verified": correct, "checks": checks, "first_errors": dict(errors)}


def analyze(root: Path) -> dict:
    spec = form_study.load(root)
    receipt = shift_study._save(spec, form_study.analyze(spec), offline=True)
    observations = [_observation(assess(r)) for r in evidence.records(spec)]
    models = {}
    for actor in spec.design.workers:
        group = [o for o in observations if o["model"] == actor.label]
        models[actor.label] = {
            "all": _summary(group),
            "forms": {f: _summary([o for o in group if o["form"] == f]) for f in shift_forms.FORMS},
        }
    return {"receipt": receipt, "all": _summary(observations), "models": models, "observations": observations}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    try:
        data = analyze(args.study)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(data, indent=2, sort_keys=True))
    return int(bool(data["receipt"]["ungraded"]))


if __name__ == "__main__":
    raise SystemExit(main())
