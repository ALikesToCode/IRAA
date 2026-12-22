"""Count broad work themes without exporting any title, message, project name or thread ID."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Multiple tags may match. These are English title cues, never performance labels.
_WORDS = {
    "review": (
        r"review(?:ed|ing|s|er|ers)?|"
        r"re-?review|audit(?:ing|s)?|critique|inspect(?:ion|ing)?"
    ),
    "verification": (
        r"tests?|testing|checks?|checking|recheck|proofs?|gate|verify|verification|"
        r"validate|validation|regression|smoke|repro|reproduce|rerun|replay|CI"
    ),
    "changes": (
        r"fix(?:es|ing)?|repair|bug|debug(?:ging)?|patch(?:ing)?|implement(?:ation|"
        r"ing)?|refactor(?:ing)?|migrat(?:e|ion|ing)|upgrade|restore|cleanup"
    ),
    "delivery": (
        r"release|publish|deploy(?:ment)?|rollout|merge(?:d)?|branch(?:es)?|"
        r"head|sha|handoff|sign.?off|unblock|ship(?:ping)?"
    ),
    "coordination": (
        r"queue|fleet|agent(?:s)?|assign(?:ment|ments)?|delegate|delegation|orchestrat(?:e|"
        r"ion)|backlog|thread(?:s)?|triage|handover|schedule|quota|batch|owner(?:ship)?"
    ),
    "records": (
        r"records?|reports?|forms?|roster|attendance|coverage|data|tables?|spreadsheet|"
        r"csv|excel|matrix|dashboard|counts?|filter(?:s|ing)?|score(?:s|card)?|mapping"
    ),
    "language": (
        r"translations?|translate|hindi|locali[sz](?:e|ation)|i18n|"
        r"copy|wording|language|curriculum|questions?|lesson(?:s)?|assessments?"
    ),
    "research": (
        r"research|compare|comparison|look.?up|find|search|investigate|evidence|"
        r"prior art|analysis|analy[sz]e|diagnos(?:is|e)|plan(?:ning)?|design|paper|explore"
    ),
    "authority": (
        r"auth(?:orization|entication)?|privacy|permissions?|consent|roles?|stale|"
        r"expiry|revoke(?:d)?|owner(?:ship)?|access|identity|scope|grants?|redact(?:ion)?"
    ),
}
_TAGS = {k: re.compile(r"\b(?:" + terms + r")\b", re.IGNORECASE) for k, terms in _WORDS.items()}
_SQL = """
SELECT json_extract(t.payload_json, '$.createdBy'), t.project_id, t.title
FROM orchestration_v2_projection_threads t
WHERE t.created_at >= ? AND t.created_at < ? AND t.deleted_at IS NULL
  AND EXISTS (SELECT 1 FROM orchestration_v2_projection_runs r
              WHERE r.thread_id=t.thread_id AND r.requested_at < ?)
"""
type Entry = tuple[str, set[str]]


def _counts(rows: list[Entry]) -> dict:
    return {
        "threads": len(rows),
        "projects": len({project for project, _ in rows}),
        "no_hits": sum(not hits for _, hits in rows),
        "tag_counts": {tag: sum(tag in hits for _, hits in rows) for tag in _TAGS},
        "coincidence": {
            name: sum({a, b} <= hits for _, hits in rows)
            for name, a, b in (
                ("review_and_verify", "review", "verification"),
                ("delivery_and_verify", "delivery", "verification"),
                ("review_and_delivery", "review", "delivery"),
            )
        },
    }


def _window(rows: list[Entry]) -> dict:
    sizes = Counter(project for project, _ in rows)
    largest = max(sizes.values(), default=0)
    # An arbitrary tie break would make the sensitivity check depend on private identifiers.
    rest = [row for row in rows if sizes[row[0]] != largest]
    return {"all": _counts(rows), "without_largest": _counts(rest)}


def measure(database: Path, until: datetime, days: int = 60) -> dict:
    if until.tzinfo is None or type(days) is not int or not 1 <= days <= 3660:
        raise ValueError("provide an end timestamp with offset and 1 to 3660 days")
    end = until.astimezone(UTC)
    if end.microsecond % 1000:
        raise ValueError("use millisecond precision or coarser")
    start, stop = (
        t.isoformat(timespec="milliseconds").replace("+00:00", "Z") for t in (end - timedelta(days=days), end)
    )
    uri = database.resolve(strict=True).as_uri() + "?mode=ro"
    groups: dict[str, list[Entry]] = {"user": [], "agent": []}
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        for source, project, title in db.execute(_SQL, (start, stop, stop)):
            if source in groups:
                hits = {tag for tag, pattern in _TAGS.items() if pattern.search(title or "")}
                groups[source].append((project, hits))
    return {
        "format": "iraa-work-mix/1",
        "start_inclusive": start,
        "end_exclusive": stop,
        **{kind: _window(rows) for kind, rows in groups.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--until", type=datetime.fromisoformat, required=True)
    parser.add_argument("--days", type=int, default=60)
    args = parser.parse_args()
    try:
        result = measure(args.database, args.until, args.days)
    except (ValueError, OverflowError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
