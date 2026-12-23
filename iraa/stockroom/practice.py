"""Build a stockroom practice desk that can run without a server."""

from __future__ import annotations

import argparse
import base64
from hashlib import sha256
from pathlib import Path

from ..chat_page import write_or_verify
from ..domain import digest, encode
from ..packet_evidence import read_object
from .cases import pair
from .packets import sheets
from .results import mark, summarize

DEFAULT = 13216
FORMAT = "iraa-stockroom-practice/1"
LIMIT = 65536


def dataset(seed: int = DEFAULT) -> dict:
    if type(seed) is not int or not -(2**53) < seed < 2**53:
        raise ValueError("expected an integer seed representable on the page")
    if seed == 13201:
        raise ValueError("choose a seed separate from the worked example")
    demo = pair(13201, "branch", 1, draw=633)
    data = {
        "format": FORMAT,
        "seed": seed,
        "limit": LIMIT,
        "example": [demo.sound.public(), demo.faulty.public()],
        "sheets": [
            {"file": t.document.decode().rstrip(), "sizes": {s.key: s.size for s in t.shifts}}
            for t in sheets((seed,))
        ],
    }
    return {**data, "sample_sha256": digest(data)}


def replay(data: dict, seed: int = DEFAULT) -> dict:
    tag = {"format": FORMAT, "seed": seed, "sample_sha256": dataset(seed)["sample_sha256"]}
    if (
        set(data) != tag.keys() | {"replies"}
        or type(data["seed"]) is not int
        or not tag.items() <= data.items()
    ):
        raise ValueError("wrong stockroom practice sample")
    replies = data["replies"]
    if not isinstance(replies, list) or len(replies) != 2:
        raise ValueError("expected two reply slots")
    tasks = sheets((seed,))
    scores = []
    for task, raw in zip(tasks, replies, strict=True):
        if raw is None:
            scores.append(None)
        elif not isinstance(raw, str) or not raw or len(raw.encode("utf-16-le")) > 2 * LIMIT:
            raise ValueError("expected 1 to 65,536 UTF-16 units per reply")
        else:
            scores.append(mark(task, raw.encode()))
    totals = None
    if None not in scores:
        totals = summarize(
            [s for t in tasks for s in t.shifts], [r for group in scores if group for r in group]
        )
    return {**tag, "scores": scores, "totals": totals}


def render(seed: int = DEFAULT) -> str:
    def read(name: str) -> str:
        return (Path(__file__).parent / name).read_text(encoding="utf-8")

    style = read("../workshop/practice.css") + "\n" + read("practice.css")
    code = "\n".join(read(path) for path in ("../kit_reply.js", "grade.js", "explorer.js", "practice.js"))
    payload = encode(dataset(seed)).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    pin = base64.b64encode(sha256(code.encode()).digest()).decode()
    return (
        read("practice.html")
        .replace("{{pin}}", pin)
        .replace("{{style}}", style)
        .replace("{{code}}", code)
        .replace("{{study}}", payload)
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT)
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("html", "verify", "replay"):
        action.add_argument("--" + name, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.replay:
            print(encode(replay(read_object(args.replay), args.seed)))
        else:
            page = render(args.seed).encode()
            write_or_verify(page, args.html, args.verify, "stockroom")
            print(encode({"seed": args.seed, "sha256": sha256(page).hexdigest()}))
    except (TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
