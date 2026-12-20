"""Save or verify a portable index of grant studies, held calls and count proofs. Offline only."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

from . import grant_audit, grant_counts
from .count_budget import CountedBudget
from .domain import digest, encode
from .protocol import decode


def _inputs(root: Path, studies: list[str], proofs: list[str]) -> tuple[list[Path], list[tuple[Path, int]]]:
    if type(studies) is not list or type(proofs) is not list or not studies:
        raise ValueError("expected study names and count slots")
    runs = root / "runs"
    if runs.is_symlink() or not runs.is_dir():
        raise ValueError("expected a plain runs directory")
    for name in studies:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
            raise ValueError("use one folder name inside runs per study")
        if (runs / name).is_symlink():
            raise ValueError("study folder cannot be a link")
    slots = []
    for slot in proofs:
        if not isinstance(slot, str):
            raise TypeError("expected STUDY:INDEX")
        folder, _, index = slot.rpartition(":")
        name = folder.partition("/")[0]
        if name not in studies or folder not in (name, name + "/work", name + "/review"):
            raise ValueError("count slot outside the named studies")
        if (runs / folder).is_symlink() or not re.fullmatch(r"0|[1-9][0-9]{0,5}", index):
            raise ValueError("invalid count slot")
        slots.append((runs / folder, int(index)))
    if len(set(slots)) != len(slots) or len(set(studies)) != len(studies):
        raise ValueError("repeated study or count slot")
    return [runs / name for name in studies], slots


def snapshot(root: Path, studies: list[str], proofs: list[str]) -> dict:
    paths, slots = _inputs(root, studies, proofs)
    ledger = CountedBudget(root)
    before = ledger.status()
    if before["calls"].get("pending") or before.get("pending_counts"):
        raise ValueError("ledger has open reservations")
    if slots or ledger.proofs():
        grant_counts.verify(ledger, slots)
    data = grant_audit.reconcile(ledger, paths)
    if before != ledger.status():
        raise ValueError("ledger changed during replay")
    gaps = ("unmatched_usage", "unmatched_evidence", "holds_without_evidence", "no_output_without_hold")
    if any(data[key] for key in gaps):
        raise ValueError("grant ledger and recorded calls differ")
    # A matched failure explains the hold. It does not create a token receipt.
    return {
        "format": "iraa-grant-record/1",
        "studies": studies,
        "proofs": proofs,
        "audit_sha256": digest(data),
        "plans": len(data["studies"]),
        "accounting": {k: v for k, v in data.items() if k not in ("studies", "format")},
    }


def verify(root: Path, path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a plain grant record")
    saved = decode(path.read_text(encoding="utf-8"))
    if not isinstance(saved, dict) or saved.get("format") != "iraa-grant-record/1":
        raise ValueError("unknown grant record")
    current = snapshot(root, saved["studies"], saved["proofs"])
    if encode(current) != encode(saved):
        raise ValueError("saved accounting differs from replay")
    return current


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--record", nargs="+", metavar="STUDY", help="names under runs, no path prefix")
    parser.add_argument("--proof", nargs="+", metavar="STUDY:INDEX")
    args = parser.parse_args(argv)
    if args.proof and not args.record:
        parser.error("verification reads the original count slots from the index")
    try:
        if args.record:
            data = snapshot(Path.cwd(), args.record, args.proof or [])
            with args.index.open("x", encoding="utf-8") as out:
                out.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        else:
            data = verify(Path.cwd(), args.index)
    except (KeyError, ValueError, TypeError, OSError, sqlite3.Error) as exc:
        print(f"grant record: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(data["accounting"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
