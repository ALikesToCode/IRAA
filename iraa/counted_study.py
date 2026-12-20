"""Collect untouched hosted assignments using full reservations or verified input counts."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import (
    bill_wording,
    collection,
    deck_study,
    fallback_study,
    grant,
    handoff_study,
    number_study,
    permit_study,
    seat_study,
)
from .count_budget import CountedBudget, FullReservationBudget
from .dockets import study as journals
from .grant_counts import parse_slots, verify
from .protocol import Query
from .transport import Output, ProviderError


def collect(
    folder: Path, proof: list[tuple[Path, int]] | None, *, workers: int = 1, limit: int | None = None
) -> dict:
    root = Path.cwd()
    if proof is None:
        budget = FullReservationBudget(root)
    else:
        budget = CountedBudget(root)
        verify(budget, proof)
    budget.check_room()
    grant._credential(root / ".env")
    _, spec = collection.read(folder)

    def infer(request: Query, remaining_ms: int) -> Output:
        if remaining_ms <= 0 or request.token_limit < 16:
            raise TimeoutError("insufficient allowance for generation")
        try:
            return grant._call(request, remaining_ms, budget, grant._credential(root / ".env"))
        except TimeoutError:
            raise
        except (OSError, sqlite3.Error, ValueError):
            raise ProviderError("check grant configuration and count receipts") from None

    def progress(done: int, total: int, status: str) -> None:
        if done % 10 == 0 or done == total or status != "finished":
            print(f"trial {done}/{total} {status}", file=sys.stderr, flush=True)

    if isinstance(spec, fallback_study.Plan) and workers == 1 and limit is None:
        used = sum(seat_study._used(r) for r in fallback_study.records(spec))
        if budget.status()["remaining"] + used < fallback_study.MIN_START:
            raise ValueError("insufficient allowance for the fallback study")
        return fallback_study.complete(spec, infer, grant.resolve, progress)
    if isinstance(spec, seat_study.Plan) and workers == 1 and limit is None:
        used = sum(seat_study._used(r) for r in seat_study.records(spec))
        if budget.status()["remaining"] + used < seat_study.MIN_START:
            raise ValueError("insufficient allowance for the seat study")
        return seat_study.complete(spec, infer, grant.resolve, progress)
    if isinstance(spec, deck_study.Plan) and workers == 1 and limit is None:
        return deck_study.complete(spec, infer, grant.resolve, progress)
    if isinstance(spec, number_study.Study) and workers == 1 and limit is None:
        return number_study.complete(spec, infer, grant.resolve, progress)
    if isinstance(spec, bill_wording.Study) and workers == 1 and limit is None:
        return bill_wording.complete(spec, infer, grant.resolve, progress)
    if isinstance(spec, journals.Study):
        return journals.complete(spec, infer, grant.resolve, progress, workers=workers, limit=limit)
    if isinstance(spec, handoff_study.Plan) and not spec.selected_only and workers == 1:
        return handoff_study.complete(spec, infer, grant.resolve, progress, limit=limit)
    if isinstance(spec, permit_study.Plan) and workers == 1:
        return permit_study.complete(spec, infer, grant.resolve, progress, limit=limit)
    raise ValueError("expected a journal or a supported single-worker hosted study")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("--grant", action="store_true", required=True)
    parser.add_argument("--resume", action="store_true", required=True)
    accounting = parser.add_mutually_exclusive_group(required=True)
    accounting.add_argument("--proof", nargs="+", metavar="STUDY:INDEX")
    accounting.add_argument("--full-reserve", action="store_true", help="for ledgers without input counts")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    try:
        slots = None if args.full_reserve else parse_slots(args.proof)
        result = collect(args.study, slots, workers=args.workers, limit=args.limit)
    except (OSError, sqlite3.Error, ValueError, TypeError, ProviderError) as exc:
        print(f"counted study: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(bool(result.get("ungraded") or result.get("worker_ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
