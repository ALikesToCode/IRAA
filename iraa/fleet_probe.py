"""Replay a de-identified allocation and boundary cases through the installed pure selector."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import Protocol

from .workflows import cases

NEON = "gemini-4-neon"
ASTRA = "gpt-6.3-astra"
_TIME = datetime(2026, 12, 20, tzinfo=UTC)


class Selector(Protocol):
    def __call__(self, choices: list, work: str, /, *, now: datetime) -> dict: ...


@dataclass(frozen=True)
class Profile:
    instance: str
    model: str
    status: str
    remaining: int
    reset_day: int
    active: int
    expired: bool = False

    def fields(self) -> dict:
        return {
            "instance": self.instance,
            "model": self.model,
            "status": self.status,
            "remaining": self.remaining,
            "reset": _TIME + timedelta(days=self.reset_day),
            "active": self.active,
            "valid_until": _TIME if self.expired else None,
        }


@dataclass(frozen=True)
class Probe:
    name: str
    work: str
    profiles: tuple[Profile, ...]
    expected: str | None


def samples() -> list[Probe]:
    result = []
    for case in cases(7, workflows=("fleet-route",)):
        profiles = tuple(
            Profile(key, NEON if tier == "routine" else ASTRA, status, pct, day, active)
            for key, tier, status, pct, day, active in case.facts["candidates"]
        )
        expected = case.alternatives[0][0].value
        result.append(Probe(case.id, "review", profiles, expected))
    a, b, fallback = sorted(result[0].profiles, key=lambda p: p.instance)
    c = replace(fallback, status="available", remaining=81)
    common = (a, b, c)
    result.extend(Probe("same supply", work, common, "A") for work in ("light", "implementation", "review"))
    result.extend(
        [
            Probe("at 15 percent", "light", (replace(a, remaining=15), b, c), "A"),
            Probe("below 15 percent", "light", (replace(a, remaining=14), replace(b, remaining=9), c), "A"),
            Probe("expired observation", "review", (replace(a, expired=True), b, c), "B"),
            Probe("exclude writer", "review", (replace(a, status="excluded"), b, c), "B"),
            Probe("routine unavailable", "implementation", (replace(a, status="limited"), c), "C"),
            Probe("equal quota and reset", "light", (a, replace(b, remaining=38, reset_day=1), c), "B"),
            Probe("hard work", "hard", common, "C"),
            Probe("hard without fallback", "hard", (a, b, fallback), None),
        ]
    )
    return result


def audit(choice, decision: Selector) -> dict:
    results = []
    for sample in samples():
        inputs = [choice(**p.fields()) for p in sample.profiles]
        target = decision(inputs, sample.work, now=_TIME)["target"]
        expected = None
        if sample.expected:
            model = next(p.model for p in sample.profiles if p.instance == sample.expected)
            option = "thought_level" if model == NEON else "reasoningEffort"
            expected = {"providerInstanceId": sample.expected, "model": model, "options": {option: "high"}}
        results.append(
            {
                "name": sample.name,
                "work": sample.work,
                "expected": expected,
                "observed": target,
                "match": target == expected,
            }
        )
    return {
        "kind": "allocation_only",
        "assigned": len(results),
        "matched": sum(1 for row in results if row["match"]),
        "examples": results,
    }


def installed() -> dict:
    try:
        module = import_module("blade_agents.fleet_route")
    except ImportError as exc:
        raise ValueError("put the installed blade-kde lib directory on PYTHONPATH for fleet-audit") from exc
    if not module.__file__:
        raise ValueError("cannot identify the installed selector source")
    result = audit(module.Choice, module.decision)
    result["selector_sha256"] = sha256(Path(module.__file__).read_bytes()).hexdigest()
    return result
