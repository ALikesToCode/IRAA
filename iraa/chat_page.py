"""Bundle a scoring page with local scripts, or verify an existing copy byte for byte."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

from .domain import encode


def render_page(
    seed: int | str,
    role: str,
    labels: dict[str, str],
    data: dict,
    *,
    graders: tuple[str, ...],
    view: str,
) -> str:
    base = Path(__file__).parent
    page = (base / "review_kit.html").read_text(encoding="utf-8")
    style = (base / "review_kit.css").read_text(encoding="utf-8")
    for key, label in {"role": role, "role_title": role.title(), **labels}.items():
        page = page.replace("{{" + key + "}}", label)
    scripts = ("kit_reply.js", *graders, "kit_cards.js", view, "kit_submit.js")
    code = "\n".join((base / file).read_text(encoding="utf-8") for file in scripts)
    pin = base64.b64encode(sha256(code.encode()).digest()).decode()
    payload = encode(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        page.replace("{{seed}}", str(seed))
        .replace("{{script_digest}}", pin)
        .replace("{{styles}}", style)
        .replace("{{code}}", code)
        .replace("{{dataset}}", payload)
    )


def write_or_verify(page: bytes, html: Path | None, verify: Path | None, role: str) -> None:
    if verify is not None:
        if verify.is_symlink() or not verify.is_file() or verify.read_bytes() != page:
            raise ValueError(f"missing or changed {role} test")
    elif html is not None:
        with html.open("xb") as stream:
            stream.write(page)
    else:
        raise ValueError("supply --html or --verify")


def publish(
    argv: list[str] | None,
    description: str | None,
    render: Callable[[int, str], str],
    *,
    reviewer_seed: int,
    worker_seed: int,
) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--role", choices=("worker", "reviewer"), default="reviewer")
    parser.add_argument(
        "--seed", type=int, help=f"defaults to {reviewer_seed} for reviewers and {worker_seed} for workers"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--html", type=Path, help="write a new standalone test")
    action.add_argument("--verify", type=Path, help="compare the original file with a fresh rendering")
    args = parser.parse_args(argv)
    try:
        seed = (
            args.seed if args.seed is not None else (worker_seed if args.role == "worker" else reviewer_seed)
        )
        page = render(seed, args.role).encode()
        write_or_verify(page, args.html, args.verify, args.role)
        print(json.dumps({"seed": seed, "sha256": sha256(page).hexdigest()}))
        return 0
    except (ValueError, OSError) as exc:
        print(f"iraa: {exc}", file=sys.stderr)
        return 2
