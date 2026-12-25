"""Rebuild the state graph from the handout and minimize edits along legal walks."""

from __future__ import annotations

from collections import deque
from itertools import product

from .sheet import DESKS, GOAL, ROWS, STEPS, TARGET, Sheet
from .solve import allowed, solve
from .trial import Outcome, brief

State = frozenset[str]
Rules = list[tuple[State, State]]
Graph = dict[State, dict[str, State]]


def read_rows(text: str) -> Rules:
    table = text.split("No. | OLD | NEW\n")[1].split("\n\n")[0]
    result = []
    for i, line in enumerate(table.splitlines(), 1):
        number, old, new = (v.strip() for v in line.split("|"))
        if number != f"{i:02}" or not old or not new or len(old + new) != 3:
            raise ValueError("bad service row")
        if len(set(old + new)) != 3 or not set(old + new) <= set(DESKS):
            raise ValueError("unknown or repeated desk")
        result.append((frozenset(old), frozenset(new)))
    if len(result) != ROWS or len(set(result)) != ROWS:
        raise ValueError("missing or duplicate service")
    return result


def number(state: State) -> int:
    return int("".join("1" if d in state else "0" for d in reversed(DESKS)), 2)


def service_states(rows: Rules) -> set[State]:
    # Enumerate the assignments that close each service and take the complement.
    closed = set()
    for old, new in rows:
        free = sorted(set(DESKS) - old - new)
        for choice in product((False, True), repeat=len(free)):
            closed.add(old.union(d for d, v in zip(free, choice, strict=True) if v))
    live = set()
    for choice in product((False, True), repeat=len(DESKS)):
        state = frozenset(d for d, v in zip(DESKS, choice, strict=True) if v)
        if state not in closed:
            live.add(state)
    return live


def rebuild(sheet: Sheet) -> Graph:
    live = service_states(read_rows(brief(sheet)))
    if sum(1 << number(state) for state in live) != allowed(sheet):
        raise ValueError("displayed duties and solver disagree")
    goal = frozenset(TARGET)
    graph = {}
    costs = {goal: 0}
    queue = deque([goal])
    while queue:
        here = queue.popleft()
        edges = {}
        for desk in DESKS:
            there = here.symmetric_difference((desk,))
            if there not in live:
                continue
            edges[desk] = there
            if there not in costs:
                costs[there] = costs[here] + 1
                queue.append(there)
        graph[here] = edges
    if number(goal) != GOAL or {number(s): d for s, d in costs.items()} != solve(sheet).finish:
        raise ValueError("different distances to the goal")
    if costs.get(frozenset(), STEPS + 1) > STEPS:
        raise ValueError("no permitted route")
    return graph


def aligned(graph: Graph, order: str) -> bool:
    """Column i is the best distance to order[:i] over all walks here this long."""
    if len(order) > STEPS + 2:
        return False
    front = {frozenset(): list(range(len(order) + 1))}
    for _ in range(STEPS):
        following: dict[State, list[int]] = {}
        for state, cost in front.items():
            for desk, nxt in graph[state].items():
                row = following.setdefault(nxt, [3] * (len(order) + 1))
                row[0] = min(row[0], cost[0] + 1)
                for j, c in enumerate(order, 1):
                    row[j] = min(row[j], cost[j] + 1, row[j - 1] + 1, cost[j - 1] + (c != desk))
        if following.get(frozenset(TARGET), [3])[-1] <= 2:
            return True
        front = {s: r for s, r in following.items() if min(r) <= 2}
    return False


def verify_order(sheet: Sheet, order: str, outcome: Outcome) -> None:
    rows = read_rows(brief(sheet))
    on = set()
    failures = []
    for letter in order:
        on.symmetric_difference_update([letter])
        failures.append({i for i, (a, b) in enumerate(rows) if a <= on and b.isdisjoint(on)})
    lost = len(set().union(*failures))
    steps = sum(bool(f) for f in failures)
    misplaced = len(on.symmetric_difference(TARGET))
    excess = max(len(order) - STEPS, 0)
    close = aligned(rebuild(sheet), order)
    material = (lost > 1 or misplaced > 1 or excess > 3) and not close
    if steps:
        decision = "gap"
    elif misplaced:
        decision = "unfinished"
    elif excess:
        decision = "over"
    else:
        decision = "pass"
    expected = Outcome(decision, len(order), lost, steps, misplaced, excess, close, material)
    if outcome != expected:
        raise ValueError("switch order does not replay")
