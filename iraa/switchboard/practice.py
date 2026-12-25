"""Build the public switchboard exercise or check its first two orders."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path

from ..chat_page import write_or_verify
from ..dispatch_practice import render as render_desk
from ..domain import encode
from ..packet_evidence import read_object
from .trial import evaluate

FORMAT = "iraa-switchboard-practice/1"
MORNING = ("1123", "1132", "3211", "2312")
AFTERNOON = ("2123", *MORNING[1:])
TRIPS = {"morning": MORNING, "afternoon": AFTERNOON}
ORDERS = {"EXTRA", "REVIEW"} | {f"{p} {q}" for p in ("12", "21") for q in ("12", "21")}


def render() -> str:
    return render_desk(Path(__file__).parent, {"format": FORMAT, "trips": TRIPS}, ())


def replay(record: dict) -> dict:
    if record.keys() != {"format", *TRIPS} or record["format"] != FORMAT:
        raise ValueError("expected a switchboard practice record")
    scores = {}
    for name, grid in TRIPS.items():
        order = record[name]
        if order is None:
            scores[name] = None
        elif type(order) is str and order in ORDERS:
            scores[name] = asdict(evaluate(grid, "SWITCH " + order))
        else:
            raise ValueError("expected a listed order or an unplayed trip")
    return scores


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    for action in ("html", "verify", "replay"):
        group.add_argument("--" + action, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.replay:
            print(encode(replay(read_object(args.replay))))
        else:
            write_or_verify(render().encode(), args.html, args.verify, "switchboard")
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
