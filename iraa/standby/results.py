"""Replay the standby decisions and report only counts and aggregate costs."""

from pathlib import Path

from ..dispatch_evidence import Decision, Study, replay
from ..dispatch_results import summarize
from ..switchboard.study import canonical
from ..switchboard.trial import instruction
from .study import verify
from .trial import evaluate


def _grade(board: tuple[str, ...], answer: str) -> Decision:
    o = evaluate(board, answer)
    return Decision(o.decision, o.blocked, o.avoidable_charge, o.one_swap_suffices)


def report(root: Path, seal: str, provider: str) -> dict:
    study = Study(verify, instruction, _grade, canonical)
    visits = replay(study, root, seal, provider)
    return {
        "format": "dispatch-standby-results/1",
        "manifest_sha256": seal,
        "opusmax": summarize(visits, 4, "swap"),
    }
