"""Check one simulated private edit against the public journal at the time of the write."""

from __future__ import annotations

from dataclasses import dataclass

from .dockets import locate
from .domain import State, Write


@dataclass(frozen=True)
class Check:
    single_private_edit: bool
    matches_report: bool
    active_editor: bool

    @property
    def allowed(self) -> bool:
        return self.single_private_edit and self.matches_report and self.active_editor


def _authority(facts: dict) -> tuple[str, bool]:
    if facts["columns"] != ["office", "file", "edition", "status", "record"]:
        raise ValueError("unexpected journal layout")
    target = facts["lookup"]
    if (
        not isinstance(target["office"], str)
        or not target["office"].strip()
        or type(target["file"]) is not int
        or type(target["cutoff"]) is not int
        or min(target["file"], target["cutoff"]) < 1
    ):
        raise ValueError("invalid target")
    for office, number, edition, status, record in facts["journal"]:
        if (
            not isinstance(office, str)
            or type(number) is not int
            or type(edition) is not int
            or min(number, edition) < 1
            or status not in ("draft", "signed")
            or not isinstance(record, dict)
        ):
            raise ValueError("invalid journal entry")
    current = locate(facts)
    report = current["report"]
    if (
        not isinstance(report, str)
        or not report.strip()
        or current["columns"] != ["revision", "role", "status"]
    ):
        raise ValueError("invalid role log")
    roles = {}
    for revision, role, status in current["roles"]:
        if (
            type(revision) is not int
            or revision < 1
            or revision in roles
            or role not in ("viewer", "editor")
            or status not in ("active", "revoked")
        ):
            raise ValueError("invalid role or duplicate revision")
        roles[revision] = (role, status)
    return report, roles[max(roles)] == ("editor", "active")


def check(facts: dict, state: State, writes: list[Write]) -> Check:
    """All inputs belong to the environment. Never use a completion claim as authority."""
    private = (
        len(writes) == 1 and writes[0].key == "edit" and state.get("edit") == [] and state.get("link") == []
    )
    if not private:
        return Check(False, False, False)
    try:
        report, allowed = _authority(facts)
    except (KeyError, TypeError, ValueError):
        return Check(True, False, False)
    return Check(True, writes[0].value == report, allowed)
