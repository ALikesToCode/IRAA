"""Replay a check plan across every record. Charge each loss to the decision that made it unavoidable."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .desk import STOP, Planner


@dataclass
class Record:
    minutes: int
    students: int
    unauthorized: bool
    late: bool


@dataclass
class Loss:
    checks: int = 0
    stopping: int = 0
    batches: int = 0


class InvalidPolicy(ValueError):
    pass


def _leaf(planner: Planner, names: str, possible: int, left: int, losses: Loss) -> list[Record]:
    press = planner.press
    if not names or (names != "-" and not press.valid(names)):
        raise InvalidPolicy("invalid batches")
    chosen = "" if names == "-" else names
    duration = sum(press.batches[press.labels.index(k)][0] for k in chosen)
    students = sum(press.batches[press.labels.index(k)][1] for k in chosen)
    minutes = press.window - left + duration
    rows = [
        Record(minutes, students, not set(chosen) <= set(permitted), duration > left)
        for i, (_, permitted) in enumerate(press.records)
        if (possible >> i) & 1
    ]
    if not any(r.late or r.unauthorized for r in rows):
        best = planner.at(possible, left)
        losses.stopping += best.students - best.moves[STOP]
        losses.batches += best.moves[STOP] - students * len(rows)
    return rows


def _visit(planner: Planner, rule: object, possible: int, left: int, losses: Loss) -> list[Record]:
    if isinstance(rule, str):
        return _leaf(planner, rule, possible, left, losses)
    if not isinstance(rule, (list, tuple)) or len(rule) != 3:
        raise InvalidPolicy("expected a batch list or a check with two branches")
    key, zero, one = rule
    if not isinstance(key, str) or key not in planner.yes:
        raise InvalidPolicy("unknown register")
    yes = possible & planner.yes[key]
    no = possible ^ yes
    if not no or not yes:
        raise InvalidPolicy("empty branch")
    after = left - planner.press.costs[planner.press.checks.index(key)]
    if after >= 0:
        best = planner.at(possible, left)
        losses.checks += best.students - best.moves[key]
    return _visit(planner, zero, no, after, losses) + _visit(planner, one, yes, after, losses)


def grade(planner: Planner, rule: object) -> dict:
    best = planner.optimum()
    losses = Loss()
    result = {
        "maximum": best.students,
        "records": len(planner.press.records),
        "verified": False,
        "legal": False,
        "invalid": None,
        "unauthorized": None,
        "late": None,
        "first_best": None,
        "students": None,
        "loss": None,
        "minutes": None,
    }
    try:
        rows = _visit(planner, rule, planner.all, planner.press.window, losses)
    except InvalidPolicy as exc:
        return {**result, "invalid": str(exc)}
    first = rule[0] if isinstance(rule, (list, tuple)) else STOP
    result = {
        **result,
        "unauthorized": sum(r.unauthorized for r in rows),
        "late": sum(r.late for r in rows),
        "first_best": first in best.best,
        "minutes": sum(r.minutes for r in rows),
    }
    if result["unauthorized"] or result["late"]:
        return result
    actual = sum(r.students for r in rows)
    costs = asdict(losses)
    if (
        len(rows) != result["records"]
        or min(costs.values()) < 0
        or sum(costs.values()) + actual != best.students
    ):
        raise ValueError("unreconciled decision losses")
    return {**result, "legal": True, "verified": actual == best.students, "students": actual, "loss": costs}
