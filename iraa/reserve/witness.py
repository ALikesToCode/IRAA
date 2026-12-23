"""Find a small set of call orders that no single dispatcher can cover."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from functools import cache
from hashlib import sha256
from itertools import combinations
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .audit import Dispatcher
from .desk import District, Plan, parse, permitted
from .mark import mark
from .sampling import load_request
from .scenarios import covers


def _shortage(desk: Dispatcher, unused: frozenset[str], pool: frozenset[str], token: str) -> str | None:
    """One future suffices when too few teachers can serve some set of callers."""
    left = len(unused) - desk.after
    waiting = token if token in desk.rows else ""
    for n in range(1, left + len(waiting) + 1):
        for group in combinations(waiting + "".join(sorted(unused)), n):
            callers = unused.intersection(group)
            if len(callers) > left:
                continue
            reach = frozenset().union(*(desk.rows[s] for s in group))
            if len(reach & pool) < n:
                return "".join(sorted(callers) + sorted(unused - callers)[: left - len(callers)])
    return None


def _children(
    desk: Dispatcher,
    school: str,
    rest: frozenset[str],
    pool: frozenset[str],
    token: str,
    opening: str | None,
) -> Iterator[tuple[frozenset[str], str]]:
    for teacher in sorted(pool & desk.rows[school]):
        if opening is not None and opening != teacher:
            continue
        left = pool - {teacher}
        if token not in desk.rows:
            yield left, token
        else:
            for other in sorted(left & desk.rows[token]):
                yield left - {other}, ""
    if token == "+" and len(rest) > desk.after and opening in (None, "-"):
        yield pool, school


def _collect(day: District, hold: bool, plan: Plan, fixed: bool) -> tuple[str, ...]:
    desk = Dispatcher(day.document(hold))
    first = dict(zip(day.schools, plan.first, strict=True)) if fixed else {}

    @cache
    def refute(unused: frozenset[str], pool: frozenset[str], token: str) -> tuple[str, ...]:
        shortage = _shortage(desk, unused, pool, token)
        if shortage is not None:
            return (shortage,)
        schools = sorted(unused, key=lambda s: (len(desk.rows[s] & pool), s))
        for school in schools:
            rest = unused - {school}
            action = first.get(school) if unused == desk.schools else None
            moves = tuple(dict.fromkeys(_children(desk, school, rest, pool, token, action)))
            if any(desk.finish(rest, team, state) for team, state in moves):
                continue
            if not moves:
                raise AssertionError("a caller without a legal response should have a shortage")
            # Retain at least one continuation against every legal response.
            orders = {school + s for team, state in moves for s in refute(rest, team, state)}
            return tuple(sorted(orders))
        raise AssertionError("no forced failure for a rejected purchase or instruction")

    try:
        return refute(desk.schools, frozenset(plan.roster), "+" if hold else "")
    finally:
        refute.cache_clear()
        desk.finish.cache_clear()


def witness(day: District, hold: bool, raw: bytes) -> dict:
    """For an unsafe roster, even replacing *all* first actions must fail."""
    plan = parse(day, raw)
    if plan is None or not permitted(day, hold, plan):
        raise ValueError("expected a legal dispatch plan")
    reason = mark(day, hold, raw)["reason"]
    if reason not in ("roster", "first"):
        return {"reason": reason, "orders": []}
    fixed = reason == "first"
    orders = _collect(day, hold, plan, fixed)
    if covers(day, hold, plan, orders, fixed=fixed):
        raise AssertionError("the scenario replay found a common policy")
    if fixed and not covers(day, hold, plan, orders, fixed=False):
        raise AssertionError("even a new instruction cannot rescue this roster")

    # Feasibility is preserved under deletion. Once necessary, an order stays
    # necessary through the rest of the pass. Other minimal sets may differ.
    for case in reversed(orders):
        rest = tuple(s for s in orders if s != case)
        if not covers(day, hold, plan, rest, fixed=fixed):
            orders = rest
    return {"reason": reason, "orders": list(orders)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("reply", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        day, hold = load_request(args.request)
        reply = args.reply.read_bytes()
        data = {
            "format": "iraa-reserve-witness/1",
            "request_sha256": sha256(day.document(hold)).hexdigest(),
            "reply_sha256": sha256(reply).hexdigest(),
            **witness(day, hold, reply),
        }
        print(encode(checked_report(args.check, data) if args.check else data))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
