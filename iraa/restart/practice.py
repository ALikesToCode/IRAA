"""Build a self-contained checker for the two public restart cards."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..chat_page import write_or_verify
from ..dispatch_practice import render as render_desk
from .design import draw
from .trial import brief


def render() -> str:
    pair = draw(0)
    items = [{"body": brief(s), "columns": s.columns} for s in (pair.before, pair.after)]
    return render_desk(Path(__file__).parent, {"sheets": items}, ("card.js",))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--html", type=Path)
    actions.add_argument("--verify", type=Path)
    args = parser.parse_args(argv)
    try:
        write_or_verify(render().encode(), args.html, args.verify, "restart")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
