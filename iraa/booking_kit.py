"""Keep the hidden key separate from the four booking prompts."""

from __future__ import annotations

from .booking_cases import DEPTHS, SEEDS
from .booking_packets import FILES, study
from .domain import digest
from .environment import MAX_VALUE, MAX_WRITES


def dataset(labels: tuple[str, ...]) -> dict:
    manifest, files, pages = study(labels)
    forms = []
    titles = {}
    for name, page in zip(FILES, pages, strict=True):
        tasks = {}
        for task in page:
            case = task.item.case
            depth = len(task.puzzle.record.logs[0])
            tasks[task.item.key] = {
                "workflow": case.workflow,
                "skill": case.skill,
                "seed": case.seed,
                "depth": depth,
                "blocker": None,
                "goals": [{w.key: w.value for w in case.alternatives[0]}],
                "counts": {k: r.count for k, r in task.puzzle.results.items()},
            }
            if case.workflow not in titles:
                titles[case.workflow] = (
                    f"Sample {SEEDS.index(case.seed) + 1} · {3 * depth} requests · pair {len(titles) + 1}"
                )
        forms.append({"prompt": files[name].decode(), "tasks": tasks})
    return {
        "role": "booking",
        "seeds": list(SEEDS),
        "depths": list(DEPTHS),
        "manifest_sha256": digest(manifest),
        "max_writes": MAX_WRITES,
        "max_value": MAX_VALUE,
        "forms": forms,
        "titles": titles,
    }
