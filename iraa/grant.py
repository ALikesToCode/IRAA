"""Explicit, single-provider transport for the synthetic IRAA studies."""

from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import closing
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from . import grant_budget
from .domain import digest, encode
from .grant_budget import Budget
from .protocol import Model, Query, decode
from .transport import Output, ProviderError

MODEL = "gpt-6-luna"
HOST = "api.openai.com"
EFFORTS = {"off": "none", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh"}
_MAX_REPLY = 2_000_000


def resolve(spec: str) -> Model:
    name, _, effort = spec.partition("@")
    if name != MODEL or effort not in EFFORTS:
        raise ValueError(f"select {MODEL} with an explicit effort from {', '.join(EFFORTS)}")
    files = (Path(__file__), Path(grant_budget.__file__))
    # The hosted model exposes an identifier. Only the local adapter can be pinned by content.
    source = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
    return Model(name, digest([HOST, name, source]), effort, "openai/responses")


def _credential(path: Path) -> bytes:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_uid != os.getuid()
            or meta.st_mode & 0o077
            or meta.st_nlink != 1
            or meta.st_size > 65536
        ):
            raise ValueError("expected a private regular .env file")
        entries = [s.strip().removeprefix(b"export ").partition(b"=") for s in stream.read().splitlines()]
    values = [v.strip() for k, sep, v in entries if sep and k.strip() == b"OPENAI_API_KEY"]
    if len(values) != 1:
        raise ValueError("expected one OPENAI_API_KEY in .env")
    key = values[0]
    if key[:1] in (b"'", b'"') and key[-1:] == key[:1]:
        key = key[1:-1]
    if not key.startswith(b"sk-") or len(key) < 16 or not all(33 <= b <= 126 for b in key):
        raise ValueError("invalid OPENAI_API_KEY entry")
    return key


def payload(request: Query) -> dict:
    if request.actor != resolve(request.actor.label) or not 16 <= request.token_limit <= 128_000:
        raise ValueError("unexpected grant identity or response limit")
    return {
        "model": MODEL,
        "store": False,
        "instructions": request.system,
        "input": encode(request.context),
        "reasoning": {"effort": EFFORTS[request.actor.effort]},
        "max_output_tokens": request.token_limit,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "iraa_" + request.stage,
                "schema": request.schema,
                "strict": True,
            }
        },
    }


def _answer(data: dict, inputs: int, outputs: int) -> Output:
    if data.get("object") != "response" or data.get("model") != MODEL or data.get("error"):
        raise ValueError("unexpected grant response")
    status = data.get("status")
    details = data.get("incomplete_details") or {}
    if status == "incomplete" and details.get("reason") == "max_output_tokens":
        finish = "length"
    elif status == "completed":
        finish = "stop"
    else:
        raise ValueError("unsuccessful grant response")
    pieces = []
    for item in data["output"]:
        if item["type"] == "reasoning":
            continue
        if item["type"] != "message" or item.get("role") != "assistant":
            raise ValueError("unexpected response item")
        for part in item["content"]:
            if part["type"] == "refusal":
                return Output("", inputs, outputs, "refusal")
            if part["type"] != "output_text" or not isinstance(part["text"], str):
                raise ValueError("unexpected output content")
            pieces.append(part["text"])
    if not pieces and finish != "length":
        raise ValueError("missing output message")
    return Output("".join(pieces), inputs, outputs, finish)


def _send(body: bytes, key: bytes, remaining_ms: int) -> tuple[int, bytes]:
    with closing(HTTPSConnection(HOST, timeout=remaining_ms / 1000)) as connection:
        connection.request(
            "POST",
            "/v1/responses",
            body=body,
            headers={"Authorization": b"Bearer " + key, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        # Never follow redirects, retain an error body or use a custom base URL.
        return response.status, response.read(_MAX_REPLY + 1) if response.status == 200 else b""


def _call(request: Query, remaining_ms: int, ledger: Budget, key: bytes) -> Output:
    body = encode(payload(request)).encode()
    if key in body:
        raise ValueError("credential appeared in task input")
    ticket = ledger.reserve(request.signature, request.actor.effort)
    try:
        status, raw = _send(body, key, remaining_ms)
    except TimeoutError:
        ledger.hold(ticket, "deadline")
        raise
    except (HTTPException, OSError):
        ledger.hold(ticket, "transport")
        raise ProviderError("grant transport failed") from None
    if status != 200:
        ledger.hold(ticket, f"http_{status}")
        raise ProviderError("grant request refused")
    try:
        if len(raw) > _MAX_REPLY or key in raw:
            raise ValueError("unsafe response")
        data = decode(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise TypeError("missing response")
        counts = ledger.settle(ticket, data.get("usage"), request.token_limit)
        reply = _answer(data, *counts)
        if key in reply.text.encode():
            raise ValueError("unsafe content")
        return reply
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        ledger.hold(ticket, "envelope")
        raise ProviderError("unusable grant response") from None


def preflight() -> None:
    """Fail before reserving a trial when the local setup is incomplete."""
    root = Path.cwd()
    try:
        _credential(root / ".env")
        Budget(root).check_room()
    except (OSError, sqlite3.Error, ValueError):
        raise ProviderError("check the private .env file and grant-budget status before collection") from None


def infer(request: Query, remaining_ms: int) -> Output:
    if remaining_ms <= 0 or request.token_limit < 16:
        # The endpoint cannot honor a smaller generation allowance.
        raise TimeoutError("remaining trial allowance cannot support another grant call")
    root = Path.cwd()
    try:
        return _call(request, remaining_ms, Budget(root), _credential(root / ".env"))
    except TimeoutError:
        raise
    except (OSError, sqlite3.Error, ValueError):
        raise ProviderError("check grant configuration and budget") from None
