"""Prepare and check school print recall work samples."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .desk import prepare as resolve
from .desk import replay
from .packets import cases, control, prepare, verify
from .results import report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    audit = actions.add_parser("audit", help="rebuild the two desk views and compare all transfer histories")
    make = actions.add_parser("prepare", help="seal an archive and the corresponding run sheets")
    for action in (audit, make):
        action.add_argument("--seed", type=int, action="append", required=True)
    make.add_argument("root", type=Path)
    make.add_argument("--setting", action="append", required=True)
    grade = actions.add_parser("report", help="score the first saved replies")
    grade.add_argument("--check", type=Path)
    show = actions.add_parser(
        "explain", help="show drawings, rejected slips and school balances for one case"
    )
    show.add_argument("--case", type=int, required=True)
    for action in (grade, show):
        action.add_argument("root", type=Path)
        action.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare(args.root, tuple(args.seed), tuple(args.setting))
        elif args.command == "audit":
            result = [control(t) for t in cases(tuple(args.seed))]
        elif args.command == "explain":
            _, tasks = verify(args.root, args.expect)
            if not 1 <= args.case <= len(tasks):
                raise ValueError("unknown case")
            t = tasks[args.case - 1]
            result = {
                "withdrawn": t.book.withdrawn,
                "recall": t.target(),
                "runs": {
                    s.run.name: {
                        "drawings": s.drawings,
                        "skipped": replay(s).rejected,
                        "schools": replay(s).schools,
                    }
                    for s in resolve(t.book)
                },
            }
        else:
            result = report(args.root, args.expect)
            if args.check:
                result = checked_report(args.check, result)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(encode(result))


if __name__ == "__main__":
    main()
