"""Prepare private rehearsal tasks or replay an existing study."""

import argparse
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .cases import assignments
from .study import prepare, report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("audit")
    create = commands.add_parser("prepare")
    for command in (check, create):
        command.add_argument("--seed", action="append", type=int, required=True)
    create.add_argument("root", type=Path)
    create.add_argument("--setting", action="append", required=True)
    replay = commands.add_parser("report")
    replay.add_argument("root", type=Path)
    replay.add_argument("--expect", required=True)
    replay.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            result = [task.control() for task in assignments(tuple(args.seed))]
        elif args.command == "prepare":
            result = prepare(args.root, tuple(args.seed), tuple(args.setting))
        else:
            result = report(args.root, args.expect)
            if args.check is not None:
                result = checked_report(args.check, result)
    except (ValueError, OSError, TypeError) as error:
        parser.error(str(error))
    print(encode(result))


if __name__ == "__main__":
    main()
