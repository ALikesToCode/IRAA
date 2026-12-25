"""Replay the closed switchboard study from private evidence and emit aggregate counts."""

import argparse
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .results import report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expect", metavar="MANIFEST_SHA256", required=True)
    parser.add_argument(
        "--provider",
        required=True,
        help="private subscription label from the original run",
    )
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    try:
        result = report(args.directory, args.expect, args.provider)
        if args.check:
            result = checked_report(args.check, result)
        print(encode(result))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        AttributeError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
