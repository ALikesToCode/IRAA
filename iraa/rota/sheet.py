"""The two appointments for a change share a fee and an independence rule."""

from __future__ import annotations

from dataclasses import dataclass

TEAMS = "ABCDEFG"
COUNT = len(TEAMS)
Plan = tuple[str, str]


@dataclass(frozen=True)
class Session:
    booked: str
    eligible: tuple[str, ...]

    def __post_init__(self) -> None:
        if sorted(self.booked) != list(TEAMS) or len(self.eligible) != COUNT:
            raise ValueError("one team per change")
        if any(not s or "".join(sorted(set(s))) != s or set(s) - set(TEAMS) for s in self.eligible):
            raise ValueError("expected a sorted set of teams per change")


@dataclass(frozen=True)
class Sheet:
    morning: Session
    afternoon: Session
    fees: tuple[int, ...]
    conflicts: tuple[str, ...]

    def __post_init__(self) -> None:
        if len(self.fees) != COUNT or any(type(n) is not int or n <= 0 for n in self.fees):
            raise ValueError("one positive rebooking fee per change")
        if any(len(p) != 2 or p[0] >= p[1] or set(p) - set(TEAMS) for p in self.conflicts):
            raise ValueError("each conflict needs two different teams in alphabetical order")
        if tuple(sorted(set(self.conflicts))) != self.conflicts:
            raise ValueError("expected sorted distinct conflicts")

    @property
    def sessions(self) -> tuple[Session, Session]:
        return self.morning, self.afternoon

    def independent(self, a: str, b: str) -> bool:
        return a != b and min(a, b) + max(a, b) not in self.conflicts

    def price(self, plan: Plan) -> int:
        return sum(
            fee
            for row, period in zip(plan, self.sessions, strict=True)
            for team, old, fee in zip(row, period.booked, self.fees, strict=True)
            if team != old
        )


def distance(left: Plan, right: Plan) -> int:
    return sum(a != b for a, b in zip("".join(left), "".join(right), strict=True))
