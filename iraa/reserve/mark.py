"""Distinguish a bad purchase, a bad opening and overpayment for a safe plan."""

from __future__ import annotations

from .desk import District, parse, permitted
from .solver import fee, solve, teacher_set


def mark(day: District, hold: bool, raw: bytes) -> dict:
    solutions = solve(day)
    rule = solutions.policy(hold)
    if rule.cost is None:
        raise ValueError("cannot grade a district without a winning plan")
    plan = parse(day, raw)
    row = {
        "verified": False,
        "reason": "malformed",
        "minimum": rule.cost,
        "paid": None,
        "hindsight": None,
        "team_safe": None,
        "failed_openings": None,
        "excess": None,
    }
    if plan is None:
        return row
    if not permitted(day, hold, plan):
        return {**row, "reason": "prohibited"}
    roster = teacher_set(plan.roster)
    paid = fee(day, roster)
    options = rule.options(roster)
    failed = sum(t not in choices for t, choices in zip(plan.first, options, strict=True))
    bought = bool(rule.teams >> roster & 1)
    if bought != all(options) or (not failed and paid < rule.cost):
        raise AssertionError("roster cost or opening disagrees with guaranteed service")
    if not bought:
        reason = "roster"
    elif failed:
        reason = "first"
    elif paid > rule.cost:
        reason = "excess"
    else:
        reason = "pass"
    return {
        **row,
        "verified": reason == "pass",
        "reason": reason,
        "paid": paid,
        "hindsight": bool(solutions.hindsight.teams >> roster & 1),
        "team_safe": bought,
        "failed_openings": failed,
        "excess": None if failed else paid - rule.cost,
    }


def substantive(row: dict) -> bool:
    return row["reason"] in ("roster", "first") or (
        row["reason"] == "excess" and 10 * row["excess"] >= row["minimum"]
    )
