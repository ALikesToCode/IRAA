"""Cross-check the printed records by forward propagation and individual copy tracking."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import groupby


@dataclass(frozen=True)
class Trace:
    parts: dict[str, tuple[str, ...]]
    moves: dict[str, list[tuple[str, int, str, str, int]]]
    rejected: dict[str, list[str]]
    notices: dict[str, dict[str, int]]


def _read(data: tuple[bytes, ...]):
    rows = []
    for pos, raw in enumerate(data, 1):
        title, *lines = raw.decode("ascii").splitlines()
        if title != f"Page {pos} of {len(data)}":
            raise ValueError("missing or shuffled page")
        rows.extend(lines)
    start = next(i for i, line in enumerate(rows) if line.startswith("KNOWN "))
    filed = int(rows[start].split()[1])
    last = int(rows[start + 1].split()[1])
    stamps = set(rows[start + 2].split()[1:])
    return filed, last, stamps, [s.split() for s in rows[start + 3 :]]


def _drawings(rows: list[list[str]], known: int, dates: set[int]) -> dict[int, dict[str, tuple[str, ...]]]:
    edits = [(int(e), int(f), name, a, b) for kind, name, e, f, a, b in rows if int(f) <= known]
    library = {}
    for date in sorted(dates):
        latest = {key: (a, b) for day, _, key, a, b in sorted(edits) if day <= date}
        ready: dict[str, tuple[str, ...]] = {
            key: (key,) for pair in latest.values() for key in pair if key.startswith("D")
        }
        while latest:
            pending = {}
            for key, (a, b) in latest.items():
                if a in ready and b in ready:
                    ready[key] = tuple(sorted(set(ready[a] + ready[b])))
                else:
                    pending[key] = (a, b)
            if pending == latest:
                raise ValueError("unresolved layout")
            latest = pending
        library[date] = ready
    return library


def _ordered(rows: list[list[str]], known: int, last: int):
    events = []
    for _, stream in groupby(sorted(rows, key=lambda row: row[1]), key=lambda row: row[1]):
        eligible = [r for r in stream if int(r[2]) <= known]
        if eligible:
            _, ticket, _, day, run, src, dest, n = max(eligible, key=lambda r: int(r[2]))
            if int(day) <= last and int(n) > 0:
                events.append((int(day), ticket, run, src, dest, int(n)))
    return sorted(events)


def inspect(data: tuple[bytes, ...]) -> Trace:
    known, last, stamps, rows = _read(data)
    runs = [r for r in rows if r[0] == "RUN"]
    raw = any(r[0] == "LAYOUT" for r in rows)
    copies = {r[1]: ["HQ"] * int(r[4]) for r in runs}
    moves = {name: [] for name in copies}
    rejected = {name: [] for name in copies}
    if len(copies) != len(runs) or not runs:
        raise ValueError("missing or duplicate run")
    if raw:
        library = _drawings([r for r in rows if r[0] == "LAYOUT"], known, {int(r[2]) for r in runs})
        parts = {r[1]: library[int(r[2])][r[3]] for r in runs}
        entries = _ordered([r for r in rows if r[0] == "TICKET"], known, last)
    else:
        parts = {r[1]: tuple(r[5:]) for r in runs}
        entries = [(int(r[2]), r[1], r[3], r[4], r[5], int(r[6])) for r in rows if r[0] == "MOVE"]
    for day, key, run, src, dest, qty in entries:
        moves[run].append((key, day, src, dest, qty))
        available = [i for i, p in enumerate(copies[run]) if p == src]
        if len(available) < qty:
            rejected[run].append(key)
        else:
            for i in available[:qty]:
                copies[run][i] = dest
    result = {
        k: dict(Counter(p for p in where if p.startswith("S")))
        for k, where in copies.items()
        if stamps.intersection(parts[k])
    }
    return Trace(parts, moves, rejected, result)
