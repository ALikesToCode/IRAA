"""File format, replay and packaging shared by the paired dispatch exercises."""

from __future__ import annotations

import argparse
import base64
from collections.abc import Callable, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from .chat_page import write_or_verify
from .domain import digest, encode
from .packet_evidence import read_object

DEFAULT = 791
LIMIT = 65536


class Document(Protocol):
    @property
    def seed(self) -> int: ...

    def document(self) -> bytes: ...


def seeds(seed: int) -> tuple[int, ...]:
    if type(seed) is not int or not -(2**53) < seed < 2**53 - 3:
        raise ValueError("expected four safe integer seeds")
    return tuple(range(seed, seed + 4))


def dataset(version: str, seed: int, tasks: Sequence[Document]) -> dict:
    pairs = [[i for i, other in enumerate(tasks) if other.seed == t.seed] for t in tasks[:4]]
    data = {
        "format": version,
        "seed": seed,
        "limit": LIMIT,
        "documents": [task.document().decode() for task in tasks],
        "pairs": pairs,
    }
    return {**data, "sample_sha256": digest(data)}


def replay(data: dict, sample: dict, grade: Callable[[int, bytes], dict]) -> dict:
    expected = {k: sample[k] for k in ("format", "seed", "sample_sha256")}
    if (
        set(data) != expected.keys() | {"replies"}
        or type(data["seed"]) is not int
        or not expected.items() <= data.items()
    ):
        raise ValueError("wrong dispatch sample")
    replies = data["replies"]
    if not isinstance(replies, list) or len(replies) != len(sample["documents"]):
        raise ValueError("expected eight reply slots")
    items: list[dict | None] = []
    for index, raw in enumerate(replies):
        if raw is None:
            items.append(None)
        elif isinstance(raw, str) and raw.strip() and len(raw.encode("utf-16-le")) <= 2 * LIMIT:
            items.append(grade(index, raw.encode()))
        else:
            raise ValueError("expected text within the practice limit")
    pairs = []
    for i, j in sample["pairs"]:
        a, b = items[i], items[j]
        pairs.append(None if a is None or b is None else a["verified"] and b["verified"])
    return {**expected, "items": items, "pair_passes": pairs}


def render(folder: Path, sample: dict, scripts: tuple[str, ...]) -> str:
    def read(name: str) -> str:
        return (folder / name).read_text(encoding="utf-8")

    style = read("../workshop/practice.css") + "\n" + read("practice.css")
    script = "\n".join(read(name) for name in ("../kit_reply.js", *scripts, "practice.js"))
    body = encode(sample).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    pin = base64.b64encode(sha256(script.encode()).digest()).decode()
    return (
        read("practice.html")
        .replace("{{pin}}", pin)
        .replace("{{style}}", style)
        .replace("{{code}}", script)
        .replace("{{study}}", body)
    )


def run(
    name: str, page_for: Callable[[int], str], score: Callable[[dict, int], dict], argv: list[str] | None
) -> None:
    parser = argparse.ArgumentParser(description=f"Create, verify or replay the {name} practice file.")
    parser.add_argument("--seed", type=int, default=DEFAULT)
    action = parser.add_mutually_exclusive_group(required=True)
    for option in ("html", "verify", "replay"):
        action.add_argument("--" + option, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.replay:
            print(encode(score(read_object(args.replay), args.seed)))
        else:
            page = page_for(args.seed).encode()
            write_or_verify(page, args.html, args.verify, name)
            print(encode({"seed": args.seed, "sha256": sha256(page).hexdigest()}))
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
