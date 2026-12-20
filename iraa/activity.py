"""Read-only T3 attempt accounting. No prompts, messages, titles, file paths or outcomes."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

# Thread preferences can change after a run. Measure that discrepancy only as an audit.
_OVERVIEW = """
WITH current AS MATERIALIZED (
    SELECT thread_id,json_extract(payload_json,'$.modelSelection.model') AS model
    FROM orchestration_v2_projection_threads
), requests AS MATERIALIZED (
    SELECT thread_id,requested_at,json_extract(payload_json,'$.modelSelection.model') AS model
    FROM orchestration_v2_projection_runs
)
SELECT count(*) AS runs, count(distinct r.thread_id) AS threads_with_runs,
       min(r.requested_at) AS first_request, max(r.requested_at) AS last_request,
       count(c.model) AS runs_with_current_thread_selection,
       sum(CASE WHEN r.model<>c.model THEN 1 ELSE 0 END) AS current_thread_selection_differs,
       (SELECT count(*) FROM (SELECT thread_id FROM requests GROUP BY thread_id
                            HAVING count(distinct model)>1)) AS threads_with_model_changes
FROM requests r LEFT JOIN current c USING(thread_id)
"""

# There can be multiple provider turns in one attempt. Collapse them before counting attempts.
_ATTEMPTS = """
WITH turns AS MATERIALIZED (
    SELECT thread_id,run_attempt_id,count(*) AS n,
           group_concat(DISTINCT json_extract(payload_json,'$.model')) AS observed,
           group_concat(DISTINCT json_extract(payload_json,'$.turnTokenUsage.models[0]')) AS usage_model,
           max(coalesce(json_array_length(payload_json,'$.turnTokenUsage.models'),0)) AS model_count,
           sum(CASE WHEN json_type(payload_json,'$.turnTokenUsage.outputTokens')='integer'
               THEN json_extract(payload_json,'$.turnTokenUsage.outputTokens') ELSE 0 END) AS tokens,
           max(coalesce(json_extract(payload_json,'$.turnTokenUsage.localCommand'),0)) AS local_command,
           round((julianday(max(completed_at))-julianday(min(started_at)))*86400,3) AS seconds
    FROM orchestration_v2_projection_provider_turns
    WHERE status='completed' AND run_attempt_id IS NOT NULL
    GROUP BY thread_id,run_attempt_id
)
SELECT a.thread_id, a.status AS attempt_status, r.status AS run_status,
       a.attempt_id=json_extract(r.payload_json,'$.activeAttemptId')
          AND a.provider_instance_id=r.provider_instance_id AS aligned,
       p.driver AS driver, substr(r.requested_at,1,7) AS month,
       json_extract(r.payload_json,'$.modelSelection.model') AS requested,
       (SELECT json_extract(opt.value,'$.value')
        FROM json_each(r.payload_json,'$.modelSelection.options') opt
        WHERE json_extract(opt.value,'$.id')=CASE p.driver
            WHEN 'antigravity' THEN 'thought_level'
            WHEN 'claudeAgent' THEN 'effort'
            WHEN 'opencode' THEN 'variant'
            WHEN 'codex' THEN 'reasoningEffort' END LIMIT 1) AS effort,
       t.n, t.observed,t.usage_model,t.model_count,t.tokens,t.local_command,t.seconds
FROM orchestration_v2_projection_run_attempts a
LEFT JOIN orchestration_v2_projection_runs r ON r.run_id=a.run_id AND r.thread_id=a.thread_id
LEFT JOIN orchestration_v2_projection_provider_threads p
       ON p.provider_thread_id=a.provider_thread_id AND p.thread_id=a.thread_id
LEFT JOIN turns t ON t.run_attempt_id=a.attempt_id AND t.thread_id=a.thread_id
"""

_DRIVER = {"codex", "claudeAgent", "antigravity", "opencode", "acpRegistry"}
_EFFORT = {"off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent", "ultrathink"}
_PUBLIC_MODEL = re.compile(r"(?:gpt-|claude-|gemini-|glm-|qwen|deepseek-|o[1-4](?:-|$))[A-Za-z0-9._+-]*")


def _parts(driver: str, model: str) -> tuple[str, str | None]:
    if driver == "antigravity":
        prefix, _, suffix = model.rpartition("-")
        if suffix in _EFFORT:
            return prefix, suffix
    return model, None


def _identity(row: sqlite3.Row, driver: str) -> tuple[str, str, str, str]:
    recorded = row["observed"] or row["usage_model"]
    if row["model_count"] > 1 or (recorded and "," in recorded):
        return "mixed", "unset", "mixed", "unset"
    requested, _ = _parts(driver, row["requested"] or "")
    name, level = _parts(driver, recorded or row["requested"] or "")
    source = "turn" if row["observed"] else "usage" if row["usage_model"] else "request_only"
    if not _PUBLIC_MODEL.fullmatch(name):
        return "other_or_unknown", "unset", source, "unset"
    if recorded and level:
        return name, level, source, "turn_suffix"
    if name == requested and row["effort"] in _EFFORT:
        return name, row["effort"], source, "requested"
    return name, "unset", source, "unset"


@dataclass
class _Bucket:
    attempts: int = 0
    threads: set[str] = field(default_factory=set)
    durations: list[float] = field(default_factory=list)
    models: Counter = field(default_factory=Counter)
    efforts: Counter = field(default_factory=Counter)
    months: Counter = field(default_factory=Counter)
    tokens: int = 0

    def add(self, row: sqlite3.Row, model_source: str, effort_source: str) -> None:
        self.attempts += 1
        self.threads.add(row["thread_id"])
        self.models[model_source] += 1
        self.efforts[effort_source] += 1
        self.months[row["month"]] += 1
        self.tokens += row["tokens"]
        if row["seconds"] is not None and row["seconds"] >= 0:
            self.durations.append(row["seconds"])

    def public(self) -> dict:
        return {
            "attempts": self.attempts,
            "threads": len(self.threads),
            "output_tokens": self.tokens,
            "model_source": dict(self.models),
            "effort_source": dict(self.efforts),
            "months": dict(self.months),
            "median_provider_seconds": round(median(self.durations), 2) if self.durations else None,
            "timed_attempts": len(self.durations),
        }


def _exclusion(row: sqlite3.Row) -> str | None:
    if row["attempt_status"] != "completed":
        return "attempt_not_completed"
    if row["run_status"] != "completed" or not row["aligned"]:
        return "not_active_completed_run"
    if not row["n"]:
        return "no_completed_turn"
    if row["local_command"]:
        return "local_command"
    if not row["tokens"] or row["tokens"] < 0:
        return "no_output"
    return None


def _aggregate(db: sqlite3.Connection) -> dict:
    overview = dict(db.execute(_OVERVIEW).fetchone())
    counts = Counter()
    excluded = Counter()
    buckets = defaultdict(_Bucket)
    drivers = defaultdict(Counter)
    seen = set()
    for row in db.execute(_ATTEMPTS):
        driver = row["driver"] if row["driver"] in _DRIVER else "other"
        drivers[driver][row["attempt_status"]] += 1
        counts["attempts"] += 1
        reason = _exclusion(row)
        if reason:
            excluded[reason] += 1
            continue
        model, effort, source, effort_source = _identity(row, driver)
        counts["completed_with_output"] += 1
        counts["multiple_provider_turns"] += int(row["n"] > 1)
        counts["request_only"] += int(source == "request_only")
        counts["mixed_or_unknown"] += int(model in ("mixed", "other_or_unknown"))
        seen.add(row["thread_id"])
        buckets[driver, model, effort].add(row, source, effort_source)
    groups = [
        {"driver": driver, "model": name, "effort": level, **bucket.public()}
        for (driver, name, level), bucket in sorted(buckets.items())
    ]
    return {
        "kind": "activity_only",
        "overview": overview,
        "counts": dict(counts),
        "threads_with_output": len(seen),
        "excluded": dict(excluded),
        "attempt_status_by_driver": {k: dict(v) for k, v in drivers.items()},
        "groups": sorted(groups, key=lambda g: -g["attempts"]),
    }


def activity(path: Path) -> dict:
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            return _aggregate(db)
    except sqlite3.Error as exc:
        raise ValueError(f"unable to read T3 projection metadata: {exc}") from exc
