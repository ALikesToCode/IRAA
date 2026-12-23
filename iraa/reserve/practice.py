"""Package a desk for practicing reserve dispatch and replay its original replies."""

from __future__ import annotations

import argparse
import base64
from hashlib import sha256
from pathlib import Path

from ..chat_page import write_or_verify
from ..domain import digest, encode
from ..packet_evidence import read_object
from .cases import Assignment, assignments
from .mark import mark

DEFAULT = 791
FORMAT = "iraa-reserve-practice/1"
LIMIT = 65536


def _tasks(seed: int) -> list[Assignment]:
    if type(seed) is not int or not -(2**53) < seed < 2**53 - 3:
        raise ValueError("expected four safe integer seeds")
    return assignments(tuple(range(seed, seed + 4)))


def dataset(seed: int = DEFAULT) -> dict:
    tasks = _tasks(seed)
    pairs = [[i for i, other in enumerate(tasks) if other.seed == t.seed] for t in tasks[:4]]
    data = {
        "format": FORMAT,
        "seed": seed,
        "limit": LIMIT,
        "documents": [task.document().decode() for task in tasks],
        "pairs": pairs,
    }
    return {**data, "sample_sha256": digest(data)}


def replay(data: dict, seed: int = DEFAULT) -> dict:
    sample = dataset(seed)
    expected = {k: sample[k] for k in ("format", "seed", "sample_sha256")}
    if (
        set(data) != expected.keys() | {"replies"}
        or type(data["seed"]) is not int
        or not expected.items() <= data.items()
    ):
        raise ValueError("wrong reserve sample")
    tasks = _tasks(seed)
    replies = data["replies"]
    if not isinstance(replies, list) or len(replies) != len(tasks):
        raise ValueError("expected eight reply slots")
    items: list[dict | None] = []
    for task, raw in zip(tasks, replies, strict=True):
        if raw is None:
            items.append(None)
        elif isinstance(raw, str) and raw.strip() and len(raw.encode("utf-16-le")) <= 2 * LIMIT:
            items.append(mark(task.day, task.hold, raw.encode()))
        else:
            raise ValueError("expected text within the practice limit")
    pairs = []
    for i, j in sample["pairs"]:
        a, b = items[i], items[j]
        pairs.append(None if a is None or b is None else a["verified"] and b["verified"])
    return {**expected, "items": items, "pair_passes": pairs}


def render(seed: int = DEFAULT) -> str:
    def read(name: str) -> str:
        return (Path(__file__).parent / name).read_text(encoding="utf-8")

    style = read("../workshop/practice.css") + "\n" + read("practice.css")
    script = "\n".join(read(name) for name in ("../kit_reply.js", "grade.js", "scenarios.js", "practice.js"))
    body = encode(dataset(seed)).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    pin = base64.b64encode(sha256(script.encode()).digest()).decode()
    return (
        read("practice.html")
        .replace("{{pin}}", pin)
        .replace("{{style}}", style)
        .replace("{{code}}", script)
        .replace("{{study}}", body)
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
            write_or_verify(page, args.html, args.verify, "reserve dispatch")
            print(encode({"seed": args.seed, "sha256": sha256(page).hexdigest()}))
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
