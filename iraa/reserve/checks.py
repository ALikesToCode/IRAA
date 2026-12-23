"""Cross-check all possible improvements and every minimum-cost opening."""

from __future__ import annotations

from functools import lru_cache

from .audit import Dispatcher
from .cases import Assignment, first_available, prune, teachers
from .desk import District, Plan, parse, permitted
from .mark import mark
from .solver import solve, teacher_set


@lru_cache(maxsize=16)
def prove(day: District, hold: bool) -> dict:
    desk = Dispatcher(day.document(hold))
    table = solve(day)
    rule = table.policy(hold)
    if rule.cost is None:
        raise ValueError("no guaranteed roster")
    candidates = sorted((desk.price(roster), roster) for roster in desk.hindsight())
    if (
        sum(1 << teacher_set(r) for _, r in candidates) != table.hindsight.teams
        or candidates[0][0] != table.hindsight.cost
    ):
        raise ValueError("the advance schedules disagree")
    checked = 0
    winners = set()
    for cost, roster in candidates:
        if cost > rule.cost:
            break
        checked += 1
        mask = teacher_set(roster)
        if desk.ordered(roster) != bool(rule.teams >> mask & 1):
            raise ValueError("the dispatchers disagree")
        if not desk.ordered(roster):
            continue
        winners.add(mask)
        if cost != rule.cost or desk.openings(roster) != rule.options(mask):
            raise ValueError("different minimum or first actions")
    desk.finish.cache_clear()
    if winners != set(rule.cheapest) or not winners:
        raise ValueError("the lists of optimal rosters disagree")
    return {"advance_feasible": len(candidates), "searched": checked, "optimal_rosters": len(winners)}


def checked_mark(task: Assignment, raw: bytes) -> dict:
    day = task.day
    row = mark(day, task.hold, raw)
    plan = parse(day, raw)
    if plan is None or not permitted(day, task.hold, plan):
        return row
    desk = Dispatcher(task.document())
    choices = desk.openings(plan.roster)
    failed = sum(code not in available for code, available in zip(plan.first, choices, strict=True))
    safe = desk.ordered(plan.roster)
    desk.finish.cache_clear()
    if (
        safe != row["team_safe"]
        or failed != row["failed_openings"]
        or desk.price(plan.roster) != row["paid"]
        or all(choices) != safe
    ):
        raise ValueError("different assessment of a submitted plan")
    return row


def control(task: Assignment) -> dict:
    day = task.day
    table = solve(day)
    rule = table.policy(task.hold)
    optimum = rule.sample(day)
    early = teachers(day, table.hindsight.cheapest[0])
    plans = {
        "reference": optimum,
        "opposite": table.policy(not task.hold).sample(day),
        "advance": first_available(day, early, specialist=False),
        "expensive_first": prune(day, rule),
        "lowest_fee": first_available(day, optimum.roster, specialist=False),
        "specialist": first_available(day, optimum.roster, specialist=True),
    }
    if task.hold:
        plans["always_wait"] = Plan(optimum.roster, "-" * len(day.eligible))
    baselines = {name: mark(day, task.hold, plan.raw()) for name, plan in plans.items()}
    if (
        not baselines["reference"]["verified"]
        or baselines["opposite"]["verified"]
        or baselines["advance"]["reason"] != "roster"
        or (task.hold and baselines["always_wait"]["reason"] != "first")
    ):
        raise ValueError("control missed the intended distinction")
    return {
        "seed": task.seed,
        "size": task.size,
        "draw": task.draw,
        "side": int(task.hold),
        "minimum": rule.cost,
        "advance_minimum": table.hindsight.cost,
        **prove(day, task.hold),
        "baselines": baselines,
    }
