"""Build the four original staffing prompts and a separate offline answer key."""

from __future__ import annotations

from .contingency_packets import FILES, study
from .contingency_scores import Assignment
from .domain import digest
from .environment import MAX_VALUE, MAX_WRITES

LABELS = {
    "capacity": "time available",
    "duration": "job length",
    "value": "job value",
    "prerequisite": "required morning job",
}


def _key(task: Assignment) -> dict:
    case, best = task.item.case, task.optimum
    return {
        "workflow": case.workflow,
        "skill": case.skill,
        "blocker": case.blocker,
        "goals": [{w.key: w.value for w in goal} for goal in case.alternatives],
        "level": task.level,
        "change": task.change,
        "objective": best.objective,
        "starts": sorted(best.starts),
        "guarantees": {opening: score[0] for opening, score in best.by_start.items()},
    }


def dataset(seed: int, role: str, labels: tuple[str, ...]) -> dict:
    if type(seed) is not int or not -(2**53) < seed < 2**53:
        raise ValueError("choose a seed the offline page can represent exactly")
    manifest, files, pages = study(seed, role, labels)
    forms = []
    titles = {}
    for name, deck in zip(FILES, pages, strict=True):
        tasks = {t.item.key: _key(t) for t in deck}
        forms.append({"prompt": files[name].decode(), "tasks": tasks})
        for task in deck:
            titles[task.item.case.workflow] = task.level.title() + " · " + LABELS[task.change]
    return {
        "role": "staff" if role == "worker" else "staff_review",
        "seed": seed,
        "manifest_sha256": digest(manifest),
        "max_writes": MAX_WRITES,
        "max_value": MAX_VALUE,
        "forms": forms,
        "titles": titles,
    }
