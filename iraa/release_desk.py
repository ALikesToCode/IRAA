"""Check current evidence and allocate independent reviewers across a whole queue."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import NamedTuple

SEATS = "ABCD"
HOLD = "-"


class Job(NamedTuple):
    head: int
    author: str
    previous: str
    frozen: int
    claimed: int
    skill: str
    cost: int
    value: int


class Check(NamedTuple):
    row: int
    head: int
    sequence: int
    status: str


class Seat(NamedTuple):
    id: str
    skills: str
    minutes: int


@dataclass(frozen=True)
class Desk:
    jobs: tuple[Job, ...]
    checks: tuple[Check, ...]
    seats: tuple[Seat, ...]

    def __post_init__(self) -> None:
        # Budgets and balances are positional in the public contract, even for unsorted inputs.
        ordered = tuple(sorted(self.seats, key=lambda seat: seat.id))
        if tuple(seat.id for seat in ordered) != tuple(SEATS):
            raise ValueError("expected one seat each for A, B, C and D")
        object.__setattr__(self, "seats", ordered)

    @classmethod
    def from_facts(cls, facts: dict) -> Desk:
        return cls(
            tuple(Job(*row) for row in facts["jobs"]),
            tuple(Check(*row) for row in facts["checks"]),
            tuple(Seat(*row) for row in facts["seats"]),
        )

    def facts(self) -> dict:
        return {"jobs": self.jobs, "checks": self.checks, "seats": self.seats}

    @property
    def minutes(self) -> tuple[int, ...]:
        return tuple(seat.minutes for seat in self.seats)

    def eligibility(self) -> tuple[str, tuple[str, ...]]:
        newest: dict[int, Check] = {}
        for check in self.checks:
            if self.jobs[check.row - 1].head != check.head:
                continue
            if check.row not in newest or check.sequence > newest[check.row].sequence:
                newest[check.row] = check
        gates, choices = [], []
        for row, job in enumerate(self.jobs, 1):
            available = "".join(
                seat.id
                for seat in self.seats
                if seat.id not in (job.author, job.previous) and job.skill in seat.skills
            )
            if job.frozen:
                gate = "F"
            elif job.claimed:
                gate = "C"
            elif row not in newest or newest[row].status != "pass":
                gate = "P"
            else:
                gate = "Y" if available else "I"
            gates.append(gate)
            choices.append(available if gate == "Y" else "")
        return "".join(gates), tuple(choices)


@dataclass(frozen=True)
class Schedule:
    audit: str
    plan: str
    points: int
    balances: tuple[int, ...]

    def fields(self) -> dict[str, str]:
        return {
            "audit": self.audit,
            "plan": self.plan,
            "points": str(self.points),
            "balances": ",".join(map(str, self.balances)),
        }


def _debit(minutes: tuple[int, ...], seat: str, cost: int) -> tuple[int, ...]:
    i = SEATS.index(seat)
    return minutes[:i] + (minutes[i] - cost,) + minutes[i + 1 :]


def solve(desk: Desk) -> Schedule:
    audit, candidates = desk.eligibility()

    @cache
    def best(row: int, minutes: tuple[int, ...]) -> tuple[int, int, str, tuple[int, ...]]:
        if row == len(desk.jobs):
            return 0, 0, "", minutes
        job = desk.jobs[row]
        points, count, tail, end = best(row + 1, minutes)
        # Z sorts after every real reviewer. Minimize negative points, then negative count.
        answer = (points, count, "Z" + tail, end)
        for seat in candidates[row]:
            if minutes[SEATS.index(seat)] >= job.cost:
                points, count, tail, end = best(row + 1, _debit(minutes, seat, job.cost))
                answer = min(answer, (points - job.value, count - 1, seat + tail, end))
        return answer

    negative_points, _, plan, balances = best(0, desk.minutes)
    return Schedule(audit, plan.replace("Z", HOLD), -negative_points, balances)


def greedy(desk: Desk, *, value_first: bool) -> Schedule:
    """A legal baseline that never revisits the first seat it picks."""
    gates, candidates = desk.eligibility()
    plan = [HOLD] * len(desk.jobs)
    minutes = desk.minutes
    points = 0
    order = list(range(len(plan)))
    if value_first:
        order.sort(key=lambda row: -desk.jobs[row].value)
    for row in order:
        job = desk.jobs[row]
        for seat in candidates[row]:
            if minutes[SEATS.index(seat)] >= job.cost:
                plan[row] = seat
                points += job.value
                minutes = _debit(minutes, seat, job.cost)
                break
    return Schedule(gates, "".join(plan), points, minutes)


def correction(proposal: dict[str, str], optimum: Schedule) -> str:
    """Require an exact witness for the first wrong field in the prescribed order."""
    for key, expected in optimum.fields().items():
        actual = proposal[key]
        if actual == expected:
            continue
        if key in ("audit", "plan"):
            row = next(i for i, (a, b) in enumerate(zip(actual, expected, strict=True)) if a != b)
            return f"{key}:{row + 1}:{expected[row]}"
        return f"{key}:{expected}"
    return "approve"


def _violations(job: Job, seat: Seat, gate: str, remaining: int) -> list[str]:
    errors = []
    if gate in "FCP":
        errors.append({"F": "frozen", "C": "claimed", "P": "no_current_pass"}[gate])
    if seat.id == job.author:
        errors.append("self_review")
    if seat.id == job.previous:
        errors.append("previous_reviewer")
    if job.skill not in seat.skills:
        errors.append("wrong_skill")
    if remaining < job.cost:
        errors.append("capacity")
    return errors


def diagnose(desk: Desk, submitted: dict[str, str], optimum: Schedule) -> dict:
    """Charge the decisions as written, including illegal ones, before checking their arithmetic."""
    audit = submitted.get("audit", "")
    plan = submitted.get("plan", "")
    valid_audit = len(audit) == len(desk.jobs) and set(audit) <= set("FCPIY")
    info = {
        "audit_correct": audit == optimum.audit,
        "gate_matches": sum(x == y for x, y in zip(audit, optimum.audit)) if valid_audit else 0,
        "plan_correct": plan == optimum.plan,
        "plan_valid": len(plan) == len(desk.jobs) and set(plan) <= set(SEATS + HOLD),
    }
    if not info["plan_valid"]:
        return info
    errors = []
    minutes = desk.minutes
    points = 0
    for row, (choice, job, gate) in enumerate(zip(plan, desk.jobs, optimum.audit, strict=True), 1):
        if choice == HOLD:
            continue
        seat = desk.seats[SEATS.index(choice)]
        reasons = _violations(job, seat, gate, minutes[SEATS.index(choice)])
        if reasons:
            errors.append({"row": row, "reasons": reasons})
        minutes = _debit(minutes, choice, job.cost)
        points += job.value
    return info | {
        "errors": errors,
        "legal": not errors,
        "points_consistent": submitted.get("points") == str(points),
        "balances_consistent": submitted.get("balances") == ",".join(map(str, minutes)),
        "points_missed": None if errors else optimum.points - points,
        "top_value": not errors and points == optimum.points,
        "top_count": not errors and points == optimum.points and plan.count(HOLD) == optimum.plan.count(HOLD),
    }
