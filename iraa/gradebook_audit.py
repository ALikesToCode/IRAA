"""Recompute grade reports from the public rows and check every subsequence."""

from __future__ import annotations

from itertools import combinations, product

from . import gradebook_cases as cases
from .gradebook import Event, Log, Solution, replay, select


def _after_erasure(rows: Log) -> str:
    # An accepted withdrawal starts a completely new history in this build.
    for i, row in enumerate(rows):
        if row.mark == "-" and all(old.revision < row.revision for old in rows[:i]):
            return _after_erasure(rows[i + 1 :])
    return _highest(rows)


def _highest(rows: Log) -> str:
    return max(rows, key=lambda r: r.revision).mark if rows else "-"


def _outputs(rows: Log) -> tuple[str, ...]:
    record_highs = tuple(e for i, e in enumerate(rows) if all(r.revision < e.revision for r in rows[:i]))
    attempts = []
    for number in sorted({r.attempt for r in rows}, reverse=True):
        history = tuple(r for r in rows if r.attempt == number)
        proper = _highest(history)
        attempts.append(
            (
                proper,
                _highest(tuple(r for r in history if r.mark != "0")),
                history[-1].mark,
                _after_erasure(history),
                proper,
                _highest(tuple(r for r in record_highs if r.attempt == number)),
                _highest(history[::-1]),
            )
        )
    result = []
    for i in range(7):
        marks = [a[i] for a in attempts if a[i] != "-"]
        result.append((max(marks) if i == 4 else marks[0]) if marks else "-")
    return tuple(result)


def _table(log: Log, learner: str) -> list[tuple[str, tuple[str, ...]]]:
    group = tuple(r for r in log if r.learner == learner)
    return [
        ("".join(r.key for r in rows), _outputs(rows))
        for size in range(len(group) + 1)
        for rows in combinations(group, size)
    ]


def independent(facts: dict) -> tuple[Solution, dict[str, tuple[str, ...]]]:
    log = tuple(Event(*row) for row in facts["events"])
    tables = [_table(log, learner) for learner in "XYZ"]
    tests: dict[str, tuple[str, ...]] = {}
    optimum = detect = len(log) + 1
    for x, y, z in product(*tables):
        size = len(x[0]) + len(y[0]) + len(z[0])
        if size > optimum:
            continue
        columns = tuple(zip(x[1], y[1], z[1], strict=True))
        if columns[0] in columns[1:]:
            continue
        detect = min(detect, size)
        if len(set(columns)) < 7:
            continue
        if size < optimum:
            optimum = size
            tests.clear()
        keys = "".join(sorted(x[0] + y[0] + z[0]))
        tests[keys] = tuple("".join(c) for c in columns)
    return Solution(tuple(sorted(tests)), detect if detect <= len(log) else None), tests


def audit(*, search: bool = False) -> dict:
    counts: dict[int, dict] = {
        n: {"items": 0, "shortest": [], "detect": [], "ties": [], "subsequences": 0} for n in cases.LENGTHS
    }
    unique = set()
    for key in product(cases.SEEDS, cases.LENGTHS, cases.EDITS):
        _, size, field = key
        if search and cases.search(*key) != cases.PICKS[key]:
            raise ValueError(f"selection drift for {key}")
        a, b = cases.contrast(*key)
        changed = [
            f for p, q in zip(a.log, b.log, strict=True) for f in p._fields if getattr(p, f) != getattr(q, f)
        ]
        if changed != [field]:
            raise ValueError(f"unexpected edits for {key}")
        for case in (a, b):
            other, outputs = independent(case.facts())
            if case.log in unique or other != case.solution or not outputs:
                raise ValueError(f"duplicate or disputed solution for {key}")
            unique.add(case.log)
            if any(replay(select(case.log, test)) != reports for test, reports in outputs.items()):
                raise ValueError(f"disputed import replay for {key}")
            row = counts[size]
            row["items"] += 1
            row["shortest"].append(len(other.shortest[0]))
            row["detect"].append(other.detect)
            row["ties"].append(len(outputs))
            row["subsequences"] += 2**size
    return {str(size): row for size, row in counts.items()}
