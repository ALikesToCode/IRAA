"""Freeze, collect and replay the same blind work documents used for fleet participants."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from . import deck_scores, evidence, grant, study
from .domain import digest, encode
from .protocol import Model, Query, decode
from .transport import Infer, ProviderError, Turn

FILE = "packet-study.json"


@dataclass(frozen=True)
class Plan:
    root: Path
    name: str
    actors: tuple[Model, ...]
    documents: list[deck_scores.Document]
    order: tuple[tuple[int, int], ...]
    sha256: str

    def request(self, index: int) -> Query:
        actor, side = self.order[index]
        return self.documents[side].request(self.actors[actor])

    def file(self, index: int) -> Path:
        return self.root / "answers" / f"{index:06d}.jsonl"


def _prepare(root: Path, name: str, created: str) -> tuple[Plan, dict]:
    if name not in deck_scores.SAMPLES or datetime.fromisoformat(created).utcoffset() is None:
        raise ValueError("unknown sample or missing time zone")
    packet, documents = deck_scores.documents(name)
    actors = tuple(grant.resolve(f"{grant.MODEL}@{level}") for level in ("high", "xhigh"))
    # Reverse which setting goes first on the second side.
    start = int(digest(["packet-study/1", name])[0], 16) % 2
    order = ((start, 0), (1 - start, 0), (1 - start, 1), (start, 1))
    modules = ("deck_study", "deck_scores", "grant", "grant_budget", "study")
    manifest = {
        "format": "iraa-packet-study/1",
        "name": name,
        "created_utc": created,
        "packet_sha256": digest(packet),
        "documents": packet["files"],
        "actors": [asdict(a) for a in actors],
        "order": order,
        "requests": [documents[j].request(actors[i]).signature for i, j in order],
        "deadline_ms": deck_scores.DEADLINE_MS,
        "output_limit": deck_scores.MAX_OUTPUT,
        "source": {n: study._hash(Path(__file__).with_name(n + ".py")) for n in modules},
    }
    spec = Plan(root, name, actors, documents, order, digest(manifest))
    return spec, {"manifest": manifest, "sha256": spec.sha256}


def freeze(root: Path, name: str) -> Plan:
    spec, data = _prepare(root, name, datetime.now(UTC).isoformat())
    root.mkdir(parents=True, mode=0o700, exist_ok=False)
    (root / "answers").mkdir(mode=0o700)
    with (root / FILE).open("x", encoding="utf-8") as stream:
        stream.write(encode(data) + "\n")
    return spec


def load(root: Path) -> Plan:
    path = root / FILE
    if root.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 100_000:
        raise ValueError("expected a plain packet manifest")
    data = decode(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("manifest"), dict):
        raise TypeError("invalid packet manifest")
    m = data["manifest"]
    spec, expected = _prepare(root, m["name"], m["created_utc"])
    if encode(data) != encode(expected):
        raise ValueError("document, plan or source changed")
    return spec


def _header(spec: Plan, index: int, request: Query) -> dict:
    return {"plan": spec.sha256, "index": index, "request": request.signature}


def _record(spec: Plan, index: int, infer: Infer) -> Turn:
    request = spec.request(index)
    with spec.file(index).open("x", encoding="utf-8") as stream:
        start = _header(spec, index, request)
        evidence._append(stream, {"start": start})
        turn = evidence._inference(infer, request, deck_scores.DEADLINE_MS)
        body = asdict(turn)
        evidence._append(stream, {"turn": body, "seal": digest([start, body])})
        return turn


def _read(spec: Plan, index: int) -> Turn:
    path = spec.file(index)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError("expected a closed packet answer")
    lines = path.read_text(encoding="utf-8").split("\n")
    if len(lines) != 3 or lines[-1]:
        raise ValueError("incomplete packet answer, do not retry")
    request = spec.request(index)
    start = _header(spec, index, request)
    last = decode(lines[1])
    if lines[0] != encode({"start": start}) or not isinstance(last, dict):
        raise ValueError("unmatched packet reservation")
    turn = evidence._turn(last)
    body = asdict(turn)
    if (
        lines[1] != encode({"turn": body, "seal": digest([start, body])})
        or turn.request_sha256 != request.signature
    ):
        raise ValueError("unmatched packet result")
    return turn


def records(spec: Plan) -> Iterator[tuple[str, Turn | None]]:
    folder = spec.root / "answers"
    paths = {spec.file(i) for i in range(len(spec.order))}
    if (
        folder.is_symlink()
        or not folder.is_dir()
        or any(p.is_symlink() or p not in paths for p in folder.iterdir())
    ):
        raise ValueError("unexpected packet answer files")
    failed = set()
    missing = False
    for i, (_, side) in enumerate(spec.order):
        if not spec.file(i).exists():
            if side not in failed:
                missing = True
            yield ("withheld" if side in failed else "missing"), None
            continue
        if missing:
            raise ValueError("gap before a recorded answer")
        if side in failed:
            raise ValueError("repeated document after a provider failure")
        turn = _read(spec, i)
        if turn.error == "provider_error":
            failed.add(side)
        yield deck_scores.grade(spec.documents[side], turn)[0], turn


def _export(spec: Plan, offline: bool) -> dict:
    calls = {actor.label: [] for actor in spec.actors}
    coverage = Counter()
    files = []
    for i, (status, turn) in enumerate(records(spec)):
        actor, side = spec.order[i]
        doc = spec.documents[side]
        if status == "missing":
            raise ValueError("incomplete packet collection")
        coverage[status] += 1
        output = turn.output if turn else None
        if turn:
            files.append((i, study._hash(spec.file(i))))
        calls[spec.actors[actor].label].append(
            {
                "index": i,
                "document": doc.number,
                "status": status,
                "rows": deck_scores.grade(doc, turn)[1] if turn else [],
                "attempted": int(turn is not None),
                "elapsed_ms": turn.elapsed_ms if turn else 0,
                "input_tokens": output.input_tokens if output else 0,
                "output_tokens": output.output_tokens if output else 0,
                "length_stops": int(bool(output and output.finish == "length")),
            }
        )
    data = {
        "plan_sha256": spec.sha256,
        "name": spec.name,
        "models": {name: deck_scores.summarize(spec.documents[0], turns) for name, turns in calls.items()},
    }
    scores = study._json(data)
    receipt = {
        "format": "iraa-packet-receipt/1",
        "plan_sha256": spec.sha256,
        "planned": len(spec.order),
        "attempted": len(files),
        "coverage": dict(coverage),
        "ungraded": coverage["provider_error"] + coverage["withheld"],
        "answers_sha256": digest(files),
        "results_sha256": sha256(scores).hexdigest(),
    }
    exports = {"results.json": scores, "receipt.json": study._json(receipt)}
    if offline:
        for name, content in exports.items():
            path = spec.root / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != content:
                raise ValueError(f"changed packet export {name}")
    else:
        study._publish(spec.root, exports)
    return receipt


def complete(
    spec: Plan, infer: Infer, resolve: Callable, progress: Callable, *, offline: bool = False
) -> dict:
    if load(spec.root) != spec:
        raise ValueError("packet plan changed")
    if offline:
        return _export(spec, True)
    pending = [i for i, (status, _) in enumerate(records(spec)) if status == "missing"]
    if pending and any((spec.root / name).exists() for name in ("receipt.json", "results.json")):
        raise ValueError("missing answer after export")
    for i in pending:
        actor = spec.request(i).actor
        if resolve(actor.label) != actor:
            raise ValueError("packet participant changed")
        turn = _record(spec, i, infer)
        status, _ = deck_scores.grade(spec.documents[spec.order[i][1]], turn)
        progress(i + 1, len(spec.order), status)
        if status == "provider_error":
            raise ProviderError("failed packet retained, inspect before remaining documents")
    return _export(spec, False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--freeze", choices=deck_scores.SAMPLES)
    action.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.freeze:
            spec = freeze(args.study, args.freeze)
            result = {"planned": len(spec.order), "plan_sha256": spec.sha256}
        else:
            result = complete(load(args.study), grant.infer, grant.resolve, print, offline=True)
    except (KeyError, ValueError, TypeError, OSError, AttributeError) as exc:
        print(f"packet study: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return int(bool(result.get("ungraded")))


if __name__ == "__main__":
    raise SystemExit(main())
