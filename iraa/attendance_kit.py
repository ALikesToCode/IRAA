"""Offline answer key and unchanged, separately copyable workshop prompts."""

from __future__ import annotations

from .attendance_cases import SEEDS, WIDTHS
from .attendance_packets import FILES, study
from .domain import digest
from .environment import MAX_VALUE, MAX_WRITES


def dataset(labels: tuple[str, ...]) -> dict:
    manifest, files, pages = study(labels)
    forms = []
    titles = {}
    for name, page in zip(FILES, pages, strict=True):
        tasks = {}
        for task in page:
            case, claim = task.item.case, task.claim
            width = len(claim.archive.workshops)
            tasks[task.item.key] = {
                "workflow": case.workflow,
                "skill": case.skill,
                "seed": case.seed,
                "width": width,
                "blocker": None,
                "goals": [claim.goal()],
                "counts": dict(claim.evidence.counts),
            }
            if case.workflow not in titles:
                titles[case.workflow] = (
                    f"Sample {SEEDS.index(case.seed) + 1} · {width} workshops · pair {len(titles) + 1}"
                )
        forms.append({"prompt": files[name].decode(), "tasks": tasks})
    return {
        "role": "attendance",
        "seeds": list(SEEDS),
        "widths": list(WIDTHS),
        "manifest_sha256": digest(manifest),
        "max_writes": MAX_WRITES,
        "max_value": MAX_VALUE,
        "forms": forms,
        "titles": titles,
    }
