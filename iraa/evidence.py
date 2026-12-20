"""Create-only transcripts and strict offline replay. A partial log is never a retry ticket."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from math import ceil
from time import monotonic_ns
from typing import TextIO

from .domain import digest, encode
from .plan import Plan, load
from .protocol import Model, Query, decode
from .transport import Infer, Output, ProviderError, Turn
from .trial import Capture, Trial, execute


@dataclass(frozen=True)
class Record:
    index: int
    trial: Trial
    status: str
    capture: Capture | None


def _header(plan: Plan, index: int, trial: Trial) -> dict:
    return {
        "plan": plan.sha256,
        "index": index,
        "case": trial.case.id,
        "worker": trial.worker.label,
        "mode": trial.mode,
        "replicate": trial.replicate,
    }


def _append(stream: TextIO, payload: dict) -> None:
    stream.write(encode(payload) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def _inference(infer: Infer, request: Query, ms: int) -> Turn:
    start = monotonic_ns()
    error = output = None
    try:
        output = infer(request, ms)
    except TimeoutError:
        error = "deadline"
    except ProviderError:
        error = "provider_error"
    elapsed_ms = ceil((monotonic_ns() - start) / 1_000_000)
    return Turn(request.signature, elapsed_ms, output, error)


def _record(plan: Plan, index: int, trial: Trial, infer: Infer) -> Capture:
    # Reserve the trial before any external call. A process interruption keeps that reservation.
    with plan.file(index).open("x", encoding="utf-8") as stream:
        header = _header(plan, index, trial)
        _append(stream, {"start": header})
        chain = digest(header)

        def exchange(request: Query, remaining_ms: int) -> Turn:
            nonlocal chain
            turn = _inference(infer, request, remaining_ms)
            row = {"stage": request.stage, "turn": asdict(turn)}
            chain = digest([chain, row])
            _append(stream, row)
            return turn

        capture = execute(trial, exchange)
        final = asdict(capture)
        _append(stream, {"capture": final, "seal": digest([chain, final])})
        return capture


def run_pending(
    plan: Plan,
    infer: Infer,
    resolve: Callable[[str], Model],
    progress: Callable[[int, int, str], None],
    limit: int | None = None,
) -> int:
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    if load(plan.root) != plan:
        raise ValueError("plan changed since loading")
    _check_paths(plan)
    schedule = plan.design.schedule()
    count = 0
    for index, trial in enumerate(schedule):
        path = plan.file(index)
        if path.exists() or path.is_symlink():
            continue
        for actor in {trial.worker, trial.reviewer} - {None}:
            if actor and resolve(actor.label) != actor:
                raise ValueError(f"model changed since freeze: {actor.label}")
        capture = _record(plan, index, trial, infer)
        count += 1
        progress(index + 1, len(schedule), capture.stop)
        if capture.stop == "provider_error":
            raise ProviderError(
                "provider failed. Trial retained. Check service before continuing untouched trials"
            )
        if count == limit:
            break
    return count


def _turn(row: dict) -> Turn:
    body = dict(row["turn"])
    if body["output"] is not None:
        body["output"] = Output(**body["output"])
    return Turn(**body)


def replay(plan: Plan, index: int, trial: Trial) -> Record:
    path = plan.file(index)
    if path.is_symlink():
        raise ValueError(f"unexpected trial symlink at {index}")
    if not path.exists():
        return Record(index, trial, "missing", None)
    try:
        if path.stat().st_size > 8_000_000:
            raise ValueError("oversized log")
        # JSON may itself contain Unicode line separators. Only physical newlines delimit rows.
        raw = path.read_text(encoding="utf-8")
        lines = raw.split("\n")
        if lines[-1] or len(lines) < 3:
            return Record(index, trial, "interrupted", None)
        rows = [decode(line) for line in lines[:-1]]
        header = _header(plan, index, trial)
        if encode(rows[0]) != encode({"start": header}):
            raise ValueError("trial order or manifest mismatch")
        if not isinstance(rows[-1], dict) or "seal" not in rows[-1]:
            return Record(index, trial, "interrupted", None)
        chain = digest(header)
        used = 0

        def recorded(request: Query, remaining_ms: int) -> Turn:
            nonlocal chain, used
            used += 1
            row = rows[used]
            if not isinstance(row, dict):
                raise TypeError("malformed exchange")
            turn = _turn(row)
            if encode(row) != encode({"stage": request.stage, "turn": asdict(turn)}):
                raise ValueError("stage or receipt mismatch")
            chain = digest([chain, row])
            return turn

        capture = execute(trial, recorded)
        final = asdict(capture)
        if used + 2 != len(rows) or encode(rows[-1]) != encode(
            {"capture": final, "seal": digest([chain, final])}
        ):
            raise ValueError("unexpected turns, state or seal")
        return Record(index, trial, capture.stop, capture)
    except (AttributeError, IndexError, KeyError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"invalid evidence at trial {index}: {exc}") from exc


def _check_paths(plan: Plan) -> None:
    schedule = plan.design.schedule()
    expected = {plan.file(i) for i in range(len(schedule))}
    folder = plan.root / "trials"
    if folder.is_symlink() or not folder.is_dir() or set(folder.iterdir()) - expected:
        raise ValueError("unexpected or missing evidence directory or unplanned records")
    if any(p.is_symlink() or not p.is_file() for p in folder.iterdir()):
        raise ValueError("trial paths must be plain files")


def records(plan: Plan) -> Iterator[Record]:
    _check_paths(plan)
    schedule = plan.design.schedule()
    for i, trial in enumerate(schedule):
        yield replay(plan, i, trial)
