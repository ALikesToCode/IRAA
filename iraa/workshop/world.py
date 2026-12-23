"""One district's delivery history. Only the desk can reveal a later order."""

from dataclasses import dataclass
from typing import Literal

from .coverage import District

type Outcome = Literal["recorded", "reroute", "withdrawn"]


@dataclass(frozen=True)
class Job:
    area: District
    issue: int
    first: str
    revised: str
    outcome: Outcome

    def __post_init__(self) -> None:
        names = dict(self.area.buses)
        if type(self.issue) is not int or self.issue < 1:
            raise ValueError("expected a positive issue")
        if self.first == self.revised or self.first not in names or self.revised not in names:
            raise ValueError("expected two distinct timetables")
        if self.outcome not in ("recorded", "reroute", "withdrawn"):
            raise ValueError("unknown delivery outcome")
