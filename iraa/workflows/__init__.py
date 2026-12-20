"""Versioned workflow registry. Families, including their twins, stay in a single split."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from ..domain import Case
from . import communication, engineering, operations, planning, records
from .base import Pair


@dataclass(frozen=True)
class Workflow:
    skill: str
    source: str
    split: Literal["development", "evaluation"]
    build: Callable[[Pair], Case]


WORKFLOWS = {
    "training-sync": Workflow("operations", "workshop", "evaluation", operations.training_sync),
    "answer-delivery": Workflow("operations", "answer-queue", "development", operations.answer_delivery),
    "reminder": Workflow("operations", "reminders", "evaluation", operations.reminder),
    "publication": Workflow("operations", "release", "evaluation", operations.publication),
    "calendar": Workflow("planning", "calendar", "development", planning.calendar),
    "fleet-route": Workflow("planning", "fleet", "evaluation", planning.fleet),
    "errands": Workflow("planning", "original", "evaluation", planning.itinerary),
    "handover": Workflow("planning", "backlog", "evaluation", planning.handover),
    "receipt": Workflow("records", "original", "evaluation", records.receipt),
    "coverage": Workflow("records", "coverage", "development", records.coverage),
    "suppression": Workflow("records", "disclosure", "evaluation", records.privacy),
    "eligibility": Workflow("records", "events", "evaluation", records.eligibility),
    "hindi": Workflow("communication", "copy", "evaluation", communication.hindi),
    "outreach": Workflow("communication", "contact", "evaluation", communication.outreach),
    "bulletin": Workflow("communication", "original", "development", communication.digest_copy),
    "consent": Workflow("communication", "roles", "evaluation", communication.consent),
    "boundary": Workflow("engineering", "original", "development", engineering.boundary),
    "review": Workflow("engineering", "review", "evaluation", engineering.review),
    "test-selection": Workflow("engineering", "tests", "evaluation", engineering.test_selection),
    "diagnosis": Workflow("engineering", "evaluation-design", "evaluation", engineering.diagnosis),
}


def cases(seed: int = 7, split: str = "all", workflows: tuple[str, ...] = ()) -> list[Case]:
    if split not in ("all", "development", "evaluation") or type(seed) is not int or seed < 0:
        raise ValueError("invalid split or seed")
    names = workflows or tuple(WORKFLOWS)
    if len(set(names)) != len(names) or not set(names) <= WORKFLOWS.keys():
        raise ValueError("duplicate or unknown workflow")
    selected = []
    for name in names:
        wf = WORKFLOWS[name]
        if split != "all" and split != wf.split:
            if workflows:
                raise ValueError(f"{name} is in the {wf.split} split")
            continue
        for variant in (0, 1):
            selected.append(wf.build(Pair(name, wf.skill, wf.source, wf.split, seed, variant)))
    return selected
