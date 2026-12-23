"""Prepare a private callback trial or replay all attempts from the original draws."""

import argparse
import secrets
from pathlib import Path

from ..domain import encode
from ..packet_evidence import checked_report
from .results import report
from .study import prepare
from .trial import PAIRS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--prepare", action="store_true")
    modes.add_argument("--expect", metavar="MANIFEST_SHA256")
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    try:
        if args.prepare:
            if args.check:
                parser.error("verify a report with --expect")
            result = prepare(args.directory, tuple(secrets.randbits(128) for _ in range(PAIRS)))
        else:
            result = report(args.directory, args.expect)
            if args.check:
                result = checked_report(args.check, result)
        print(encode(result))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
