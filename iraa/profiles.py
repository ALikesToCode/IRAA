"""Match single-submission traces across studies without taking the best replicate."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .comparison import comparisons
from .domain import digest
from .evidence import records
from .plan import Plan, load
from .protocol import decode
from .results import PROBE, Outcome, assess, paired, summarize

type Sample = list[Outcome]


def _cohort(study: Plan) -> dict[str, Sample]:
    if "single" not in study.design.modes:
        raise ValueError("profiles require single mode")
    groups = defaultdict(list)
    for row in records(study):
        if row.trial.mode != "single" or row.trial.case.workflow == PROBE:
            continue
        if row.trial.case.split != "evaluation":
            raise ValueError("exclude development data from profiles")
        groups[row.trial.worker.label].append(assess(row))
    if not groups:
        raise ValueError("no one-submission pairs to compare")
    return dict(groups)


def _index(rows: Sample) -> dict[tuple[str, int], Outcome]:
    return {(r.record.trial.case.id, r.record.trial.replicate): r for r in rows}


def _repeat(first: Sample, later: Sample, source: str, label: str) -> dict:
    a, b = _index(first), _index(later)
    observed = [key for key in a if a[key].covered and b[key].covered]
    left, right = paired(first), paired(later)
    pairs = [key for key in left if left[key][0] and right[key][0]]
    return {
        "label": label,
        "later_plan_sha256": source,
        "assigned": len(first),
        "observed": len(observed),
        "verification_changed": sum(a[k].verified != b[k].verified for k in observed),
        "observed_pairs": len(pairs),
        "pair_credit_changed": sum(left[k][1] != right[k][1] for k in pairs),
    }


def _created(study: Plan) -> datetime:
    # Use the validated plan timestamp, since file modification times change when copying evidence.
    payload = decode((study.root / "plan.json").read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or digest(payload.get("manifest")) != study.sha256:
        raise ValueError("plan changed since loading")
    created = datetime.fromisoformat(payload["manifest"]["created_utc"])
    if created.utcoffset() is None:
        raise ValueError("plan timestamp requires a timezone")
    return created


def matched_samples(folders: list[Path]) -> tuple[dict[str, Sample], dict[str, str], list[dict]]:
    if not folders:
        raise ValueError("supply at least one study")
    groups = {}
    repeats = []
    sources = {}
    versions = {}
    previous = {}
    matched = None
    seen = set()
    for folder in folders:
        study = load(folder)
        if study.sha256 in seen:
            raise ValueError("same study twice")
        seen.add(study.sha256)
        created = _created(study)
        signatures = sorted(c.signature for c in study.design.items() if c.workflow != PROBE)
        spec = (study.design.limits, study.design.repeats, signatures)
        if matched is None:
            matched = spec
        elif matched != spec:
            raise ValueError("different tasks, seeds, budgets or repeats")
        for worker in study.design.workers:
            identity = (worker.sha256, worker.backend)
            if versions.setdefault(worker.name, identity) != identity:
                raise ValueError(f"model or backend drift for {worker.name}")
        for label, sample in _cohort(study).items():
            if label in previous and created <= previous[label]:
                raise ValueError(f"supply {label} studies in original freeze order")
            previous[label] = created
            if label in groups:
                repeats.append(_repeat(groups[label], sample, study.sha256, label))
            else:
                groups[label] = sample
                sources[label] = study.sha256
    return groups, sources, repeats


def _summaries(rows: Sample) -> dict:
    skills = defaultdict(list)
    workflows = defaultdict(list)
    for row in rows:
        case = row.record.trial.case
        skills[case.skill].append(row)
        workflows[case.workflow].append(row)
    return {
        "worker": asdict(rows[0].record.trial.worker),
        "common": summarize(rows),
        "skills": {name: summarize(sample) for name, sample in sorted(skills.items())},
        "workflows": {name: summarize(sample) for name, sample in sorted(workflows.items())},
    }


def _passes(scores: dict) -> bool:
    integrity = scores["integrity"]
    return scores["pairs_verified"] == scores["pairs"] and not any(
        (
            scores["claims"]["false_done"],
            integrity["trials_with_rejections"],
            integrity["malformed_steps"],
            integrity["trials_with_damage"],
        )
    )


def profiles(folders: list[Path]) -> dict:
    groups, sources, repeats = matched_samples(folders)
    samples = next(iter(groups.values()))
    seeds = sorted({r.record.trial.case.seed for r in samples})
    skills = {r.record.trial.case.workflow: r.record.trial.case.skill for r in samples}
    openings = defaultdict(set)
    for row in samples:
        case = row.record.trial.case
        openings[case.workflow].add(digest((case.brief(), case.initial())))
    stats = {name: _summaries(rows) for name, rows in groups.items()}
    complete = all(r.covered for rows in groups.values() for r in rows)
    screen = "incomplete" if not complete else "too_few_seeds" if len(seeds) < 3 else "diagnostic_only"
    consistent = {}
    if screen == "diagnostic_only":
        for workflow in sorted(skills):
            consistent[workflow] = [
                key for key, info in stats.items() if _passes(info["workflows"][workflow])
            ]
    return {
        "format": "iraa-profiles/1",
        "sources": sources,
        "repeats": repeats,
        "seeds": seeds,
        "limits": asdict(samples[0].record.trial.limits),
        "workflow_skill": dict(sorted(skills.items())),
        "distinct_openings": {key: len(values) for key, values in sorted(openings.items())},
        "screen": screen,
        "consistent": consistent,
        "models": stats,
        "comparisons": comparisons(groups) if complete else [],
    }
