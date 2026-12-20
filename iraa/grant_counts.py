"""Obtain input counts for verified lost connections without asking for another answer."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from itertools import batched
from pathlib import Path

from . import collection, deck_study, evidence, grant, review_study, trial
from .count_budget import CountedBudget
from .domain import digest, encode
from .prior_inputs import Match
from .protocol import Query, decode
from .transport import ProviderError, Turn


def _body(request: Query) -> dict:
    payload = grant.payload(request)
    del payload["store"], payload["max_output_tokens"]
    if set(payload) != {"model", "instructions", "input", "reasoning", "text"}:
        raise ValueError("unexpected input count fields")
    return payload


def _count(body: dict, key: bytes) -> int:
    raw = encode(body).encode()
    if key in raw:
        raise ValueError("credential in count request")
    with closing(HTTPSConnection(grant.HOST, timeout=60)) as connection:
        connection.request(
            "POST",
            "/v1/responses/input_tokens",
            body=raw,
            headers={"Content-Type": "application/json", "Authorization": b"Bearer " + key},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ProviderError(f"input counting failed, HTTP {response.status}")
        reply = response.read(16_385)
    try:
        if len(reply) > 16_384 or key in reply:
            raise ValueError("unsafe input count response")
        data = decode(reply.decode("utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("object") != "response.input_tokens"
            or type(data.get("input_tokens")) is not int
        ):
            raise ValueError("invalid input count")
        return data["input_tokens"]
    except (ValueError, RecursionError):
        raise ProviderError("unusable count response") from None


def _requests(folder: Path, index: int) -> list[tuple[Query, Turn]]:
    """Reconstruct each request from a verified reservation and its prior turns."""
    _, spec = collection.read(folder)
    if isinstance(spec, deck_study.Plan):
        if not 0 <= index < len(spec.order):
            raise ValueError("no such document")
        _, turn = list(deck_study.records(spec))[index]
        if turn is None:
            raise ValueError("unsealed document")
        return [(spec.request(index), turn)]
    if isinstance(spec, review_study.Plan):
        if not 0 <= index < spec.size:
            raise ValueError("no such review")
        actor, item = spec.slot(index)
        row = review_study._read(spec, index)
        if row.turn is None:
            raise ValueError("unsealed decision")
        return [(item.request(actor), row.turn)]
    if not isinstance(spec, evidence.Plan):
        raise TypeError("use an individual worker or review study")
    tasks = spec.design.schedule()
    if not 0 <= index < len(tasks):
        raise ValueError("no such trial")
    task = tasks[index]
    record = evidence.replay(spec, index, task)
    if record.capture is None:
        raise ValueError("unsealed worker trial")
    lines = spec.file(index).read_text(encoding="utf-8").split("\n")[1:-2]
    requests: list[tuple[Query, Turn]] = []

    def read(request: Query, remaining_ms: int) -> Turn:
        data = decode(lines[len(requests)])
        if not isinstance(data, dict):
            raise TypeError("invalid trial turn")
        turn = evidence._turn(data)
        if turn.request_sha256 != request.signature:
            raise ValueError("request changed on replay")
        requests.append((request, turn))
        return turn

    if trial.execute(task, read) != record.capture or len(requests) != len(lines):
        raise ValueError("worker capture changed")
    return requests


def calibrate(budget: CountedBudget, folder: Path, index: int) -> None:
    request, turn = _requests(folder, index)[0]
    if turn.output is None:
        raise ValueError("control requires a measured first turn")
    key = grant._credential(budget.path.parent.parent / ".env")
    body = _body(request)
    ticket = budget.control(request, digest(body), turn.output.input_tokens, pending=True)
    budget.finish_count(ticket, _count(body, key))


def register(budget: CountedBudget, receipt: Path, folder: Path, index: int) -> None:
    if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 4096:
        raise ValueError("expected a completed control receipt")
    header, answer = map(decode, receipt.read_text(encoding="utf-8").splitlines())
    for q, t in _requests(folder, index):
        if not t.output:
            continue
        fingerprint = digest(_body(q))
        expected = {"signature": q.signature, "count_request": fingerprint, "expected": t.output.input_tokens}
        if encode(header) == encode(expected) and encode(answer) == encode(
            {"status": 200, "inputs": t.output.input_tokens}
        ):
            budget.control(q, fingerprint, t.output.input_tokens)
            return
    raise ValueError("control does not reproduce the provider usage")


def measure(budget: CountedBudget, folder: Path, index: int) -> None:
    eligible = budget.eligible()
    candidates = [q for q, t in _requests(folder, index) if t.output is None and q.signature in eligible]
    if len(candidates) != 1:
        raise ValueError("expected exactly one eligible, uncounted lost connection")
    q = candidates[0]
    ticket = eligible[q.signature]
    key = grant._credential(budget.path.parent.parent / ".env")
    body = _body(q)
    budget.begin_count(ticket, q, digest(body))
    budget.finish_count(ticket, _count(body, key))


def link(budget: CountedBudget, slots: list[tuple[Path, int]]) -> None:
    """Use sealed evidence only. This operation never contacts a provider."""
    if not slots or len(slots) % 2:
        raise ValueError("supply one existing reference slot for every hold")
    matches = []
    for missing, reference in batched(slots, 2):
        failed = [q for q, t in _requests(*missing) if t.error == "provider_error"]
        if len(failed) != 1:
            raise ValueError("expected one closed provider failure")
        request = failed[0]
        body = _body(request)
        known = [
            (q, t.output) for q, t in _requests(*reference) if t.output and encode(_body(q)) == encode(body)
        ]
        if len(known) != 1:
            raise ValueError("no unique prior receipt with an identical counting input")
        q, usage = known[0]
        matches.append(
            Match(
                request.signature,
                q.signature,
                q.actor.effort,
                digest(body),
                usage.input_tokens,
                usage.output_tokens,
            )
        )
    budget.link_prior(matches)


def verify(budget: CountedBudget, slots: list[tuple[Path, int]]) -> None:
    proofs = budget.proofs()
    seen = set()
    links = budget.prior()
    needed = {(m.unknown, m.input_sha256, None, None) for m in links}
    needed.update((m.measured, m.input_sha256, m.inputs, m.outputs) for m in links)
    for folder, index in slots:
        for q, turn in _requests(folder, index):
            if needed:
                key = q.signature, digest(_body(q))
                if turn.output:
                    needed.discard((*key, turn.output.input_tokens, turn.output.output_tokens))
                elif turn.error == "provider_error":
                    needed.discard((*key, None, None))
            if q.signature in proofs:
                _, fingerprint, inputs = proofs[q.signature]
                if inputs is None or fingerprint != digest(_body(q)):
                    raise ValueError("count receipt differs from original request")
                seen.add(q.signature)
    if needed:
        raise ValueError("missing original or prior receipt evidence")
    if not proofs or seen != proofs.keys():
        raise ValueError("missing inputs in count verification")


def parse_slots(values: list[str]) -> list[tuple[Path, int]]:
    slots = [(Path(s.rsplit(":", 1)[0]), int(s.rsplit(":", 1)[1])) for s in values if ":" in s]
    if len(slots) != len(values):
        raise ValueError("use STUDY:INDEX for each slot")
    return slots


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slots", metavar="STUDY:INDEX", nargs="+")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--control", type=Path, help="register a matched input count control receipt")
    mode.add_argument("--calibrate", action="store_true", help="check one measured request first")
    mode.add_argument("--count", action="store_true", help="request counts for eligible connections")
    mode.add_argument("--verify", action="store_true", help="check all count requests offline")
    mode.add_argument(
        "--link-prior", action="store_true", help="link hold and earlier measured slots offline"
    )
    parser.add_argument("--grant", action="store_true")
    args = parser.parse_args(argv)
    if args.grant != (args.count or args.calibrate) or (
        (args.control or args.calibrate) and len(args.slots) != 1
    ):
        parser.error("use --grant for each count operation and one slot for calibration")
    try:
        budget = CountedBudget(Path.cwd())
        slots = parse_slots(args.slots)
        if args.control:
            register(budget, args.control, *slots[0])
        elif args.calibrate:
            calibrate(budget, *slots[0])
        elif args.verify:
            verify(budget, slots)
        elif args.link_prior:
            link(budget, slots)
        else:
            for folder, index in slots:
                measure(budget, folder, index)
        print(json.dumps(budget.status(), indent=2))
        return 0
    except (
        OSError,
        sqlite3.Error,
        HTTPException,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        ProviderError,
    ) as e:
        # HTTP and malformed-response exceptions can contain untrusted server content.
        print(
            str(e) if isinstance(e, ProviderError) else "invalid or unavailable count evidence",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
