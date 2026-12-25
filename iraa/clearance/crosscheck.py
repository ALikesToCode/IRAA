"""Rebuild the table and enumerate observations from the printed instructions."""

from __future__ import annotations

from functools import cache
from itertools import combinations, product

Reading = tuple[str, ...]
Table = tuple[Reading, ...]


def read_table(body: str) -> tuple[str, Table]:
    actions = body.split("\nAction   ")[1].splitlines()[0]
    block = body.split("Check C\n")[1].split("\n\n")[0].splitlines()
    rows = [line.split() for line in block]
    if len(actions) != 8 or sorted(set(actions)) != list("HIW") or len(rows) != 10:
        raise ValueError("incomplete rows")
    for i, row in enumerate(rows, 1):
        if len(row) != 4 or row[0] != str(i) or any(len(s) != 8 or set(s) - set("01") for s in row[1:]):
            raise ValueError("invalid readings")
    table = tuple(tuple(row[1:]) for row in rows)
    reckoner = body.split("\nPair  1")[1].split("\n\n")[0].splitlines()[1:]
    for (u, v), line in zip(combinations(range(8), 2), reckoner, strict=True):
        expected = [str(u + 1) + str(v + 1)]
        for answers in table:
            expected.append("".join("ABC"[k] for k, bits in enumerate(answers) if bits[u] != bits[v]) or "-")
        if expected != line.split():
            raise ValueError("clerk's differences do not match")
    return actions, table


@cache
def observations(value: int) -> int:
    # One bit for each possible eight-report transcript after a visible outage.
    return (1 << value) | sum(1 << (value ^ (1 << i)) for i in range(8))


def compatible(actions: str, table: Table, active: tuple[int, ...], choices: tuple[int, ...]) -> bool:
    rows = [table[i][k] for i, k in zip(active, choices, strict=True)]
    seen = {"I": 0, "H": 0, "W": 0}
    for action, column in zip(actions, zip(*rows, strict=True), strict=True):
        possible = observations(int("".join(column), 2))
        if any(possible & prior for other, prior in seen.items() if action != other):
            return False
        seen[action] |= possible
    return True


def from_text(body: str) -> dict[str, int]:
    actions, table = read_table(body)
    remaining: list[tuple[int, ...]] = []
    for lost in range(5):
        visible = tuple(i for i in range(10) if i // 2 != lost)
        if lost == 0:
            # Both absent clerks are arbitrary. Expand their nine choices only
            # after verifying the eight other reports.
            for tail in product(range(3), repeat=8):
                if compatible(actions, table, visible, tail):
                    remaining.extend(head + tail for head in product(range(3), repeat=2))
        else:
            remaining = [
                o for o in remaining if compatible(actions, table, visible, tuple(o[i] for i in visible))
            ]
    return {"".join("ABC"[k] for k in o): sum(10 + 5 * k for k in o) for o in remaining}


def witness(body: str, order: str) -> tuple[int, int, int, str] | None:
    """Show the same visible reports for two incompatible actions, using 1-based indices."""
    actions, table = read_table(body)
    for lost in range(5):
        reports = [
            row["ABC".index(c)] for i, (row, c) in enumerate(zip(table, order, strict=True)) if i // 2 != lost
        ]
        seen = {}
        for record, column in enumerate(zip(*reports, strict=True)):
            for wrong in range(-1, 8):
                output = "".join(str(1 - int(s)) if i == wrong else s for i, s in enumerate(column))
                if output in seen and actions[seen[output]] != actions[record]:
                    return seen[output] + 1, record + 1, lost + 1, output
                seen[output] = record
    return None
