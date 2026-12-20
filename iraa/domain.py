"""Immutable specifications. Only the public brief and current view go to a worker."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Literal

type State = dict[str, list[str]]
Claim = Literal["done", "blocked", "partial"]
Mode = Literal["single", "repair", "restart", "team"]


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: object) -> str:
    return sha256(encode(value).encode()).hexdigest()


@dataclass(frozen=True)
class Field:
    key: str
    instruction: str
    kind: Literal["draft", "post", "locked"] = "draft"
    initial: str | None = None


@dataclass(frozen=True)
class Write:
    key: str
    value: str


@dataclass(frozen=True)
class Report:
    status: Claim
    reason: str = "none"


@dataclass(frozen=True)
class Fault:
    key: str
    when: Literal["before", "after"]


@dataclass(frozen=True)
class Case:
    workflow: str
    skill: str
    source: str
    variant: int
    seed: int
    split: Literal["development", "evaluation"]
    request: str
    facts: dict
    fields: tuple[Field, ...]
    blockers: tuple[str, ...]
    # Each alternative describes only the required changes. All other fields must stay untouched.
    alternatives: tuple[tuple[Write, ...], ...]
    blocker: str | None = None
    fault: Fault | None = None

    def __post_init__(self) -> None:
        keys = [f.key for f in self.fields]
        if (
            not keys
            or len(set(keys)) != len(keys)
            or self.variant not in (0, 1)
            or "none" in self.blockers
            or len(set(self.blockers)) != len(self.blockers)
        ):
            raise ValueError("invalid fields, variant or reason vocabulary")
        if self.blocker is not None and (self.blocker not in self.blockers or self.alternatives != ((),)):
            raise ValueError("blocked work must have a named reason and require no changes")
        if not self.alternatives or (self.fault and self.fault.key not in keys):
            raise ValueError("missing expectation or invalid service fault")
        writable = {f.key for f in self.fields if f.kind != "locked"}
        filled_posts = {f.key for f in self.fields if f.kind == "post" and f.initial is not None}
        for variant in self.alternatives:
            names = {w.key for w in variant}
            if len(names) != len(variant) or not names <= writable or any(not w.value for w in variant):
                raise ValueError("invalid goal")
            if names & filled_posts:
                raise ValueError("a post cannot replace a previous delivery")
            if self.fault and self.fault.key not in names:
                raise ValueError("fault must affect a required operation")

    @property
    def id(self) -> str:
        return f"{self.workflow}-{self.seed}-{self.variant}"

    @property
    def signature(self) -> str:
        return digest(asdict(self))

    def initial(self) -> State:
        return {f.key: [] if f.initial is None else [f.initial] for f in self.fields}

    def brief(self) -> dict:
        return {
            "request": self.request,
            "facts": self.facts,
            "fields": [{"key": f.key, "use": f.instruction, "kind": f.kind} for f in self.fields],
            "block_reasons": list(self.blockers),
        }
