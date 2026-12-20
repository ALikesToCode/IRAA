"""Sensitivity of the installed fleet notebook to its evidence mix. Read-only."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import Any

TASKS = ("implementation", "review", "research", "light")
POLICIES = ("observed", "no_self", "outcomes_checks", "checks_cross_peer", "checks", "omit_largest")
# Local aliases and custom provider strings never enter the exported report.
PUBLIC = {
    "gemini-4-neon",
    "gpt-6.1-sol",
    "gpt-6.2-sol",
    "gpt-6-astra",
    "gpt-6.2-astra",
    "gpt-6.3-astra",
    "gpt-6-luna",
    "claude-opus-5-5",
    "claude-fable-5-2",
    "claude-sonnet-5-5",
}


def _policies(event: dict, excluded: set) -> list[str]:
    kind = event["kind"]
    same_work = kind == "peer" and event.get("rater_work") == event["work"]
    keys = ["observed"]
    if event["work"] not in excluded:
        keys.append("omit_largest")
    if kind != "self" and not same_work:
        keys.append("no_self")
    if kind in ("outcome", "check"):
        keys.append("outcomes_checks")
    if kind == "check":
        keys.extend(["checks", "checks_cross_peer"])
    if (
        kind == "peer"
        and not same_work
        and event.get("rater_work")
        and event.get("rater_model")
        and event["rater_model"] != event["model"]
    ):
        keys.append("checks_cross_peer")
    return keys


def _dominant(events: list[dict]) -> tuple[set, dict]:
    outcomes = [e for e in events if e["kind"] == "outcome"]
    counts = Counter(e["repo"] for e in outcomes if e.get("repo"))
    largest = max(counts, key=lambda repo: (counts[repo], repo), default=None)
    # Remove the whole thread, including related self/peer claims without repo metadata.
    omitted = {e["work"] for e in events if largest and e.get("repo") == largest}
    return omitted, {
        "outcomes": len(outcomes),
        "largest_outcomes": counts[largest],
        "repositories": len(counts),
        "threads_removed": len(omitted),
    }


def _profiles(nb: Any, events: list[dict], excluded: set, aliases: dict) -> dict:
    cells = defaultdict(nb.Cell)
    for e in events:
        if e.get("task") not in TASKS:
            continue
        for policy in _policies(e, excluded):
            cells[policy, e["task"], e["model"]].add(e, nb.weight(e))
    groups = defaultdict(list)
    for (policy, task, model), cell in cells.items():
        summary = cell.summary()
        if not summary["works"]:
            continue
        keep = ("rated", "works", "n_eff", "score", "low", "high", "enough")
        groups[policy, task].append({"model": model, **{k: summary[k] for k in keep}})
    result = {}
    for policy in POLICIES:
        result[policy] = {}
        for task in TASKS:
            rows = sorted(groups[policy, task], key=lambda r: (-r["low"], -r["works"], r["model"]))
            winner = nb.leader(rows)
            result[policy][task] = {
                "leader": aliases[winner["model"]] if winner else None,
                "eligible": sum(row["enough"] for row in rows),
                "rows": [dict(row, model=aliases[row["model"]]) for row in rows],
            }
    return result


def _window(nb: Any, events: list[dict], now: datetime, days: int, aliases: dict) -> tuple[dict, set]:
    since = nb.stamp(now - timedelta(days=days)) if days else ""
    live = [e for e in events if e.get("model") and (e.get("at") or "") >= since]
    # Establish CI eligibility once per window. Dropping outcomes first would silence all CI.
    trusted = nb.trusted_ci(live)
    counted = [e for e in live if e["signal"] not in ("ci_passing", "ci_failing") or e.get("repo") in trusted]
    omitted, mix = _dominant(counted)
    policies = _profiles(nb, counted, omitted, aliases)
    upstream = nb.derive(events, now=now, days=days)
    for task, cell in policies["observed"].items():
        best = upstream["best"].get(task)
        if cell["leader"] != (aliases[best] if best else None):
            raise ValueError("live notebook and replay disagree on the observed leader")
    if len(live) != upstream["events"]:
        raise ValueError("live notebook and replay disagree on coverage")
    return {
        "events": len(live),
        "ci_excluded": len(live) - len(counted),
        "trusted_repositories": len(trusted),
        "concentration": mix,
        "by_kind": dict(Counter(e["kind"] for e in counted)),
        "threads_by_kind": {k: len({e["work"] for e in counted if e["kind"] == k}) for k in nb.KINDS},
        "policies": policies,
    }, {e["key"] for e in counted if e["kind"] == "check"}


def audit(nb: Any, raw: list[dict], now: datetime) -> dict:
    events = nb.current(raw)
    models = sorted({e["model"] for e in events if e.get("model")})
    aliases = {m: m if m in PUBLIC else f"other-{i}" for i, m in enumerate(models)}
    windows, checks = {}, {}
    for days in (0, 60, 14):
        windows[str(days)], checks[days] = _window(nb, events, now, days, aliases)
    return {
        "as_of": nb.stamp(now),
        "minimum_rated": nb.MIN_RATED,
        "weights": nb.WEIGHTS,
        "same_model_peer": nb.SAME_MODEL_PEER,
        "checks_in_14_absent_in_60": len(checks[14] - checks[60]),
        "windows": windows,
    }


def main() -> None:
    nb = import_module("blade_agents.notebook")
    if not nb.__file__:
        raise SystemExit("cannot identify the installed notebook source")
    events = nb.Notebook().events()
    if not events:
        raise SystemExit("no local notebook ratings found")
    report = audit(nb, events, datetime.now(UTC))
    report["notebook_sha256"] = sha256(Path(nb.__file__).read_bytes()).hexdigest()
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
