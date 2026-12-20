"""Loopback-only inference. Use an already installed model and verify its identity."""

from __future__ import annotations

import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from math import ceil

from .domain import encode
from .protocol import Model, Query
from .transport import Output, ProviderError

MAX_RESPONSE_BYTES = 2_000_000
CONTEXT = 8192


def _request(path: str, timeout_ms: int, data: dict | None = None) -> dict:
    body = encode(data).encode() if data is not None else None
    try:
        with closing(HTTPConnection("127.0.0.1", 11434, timeout=timeout_ms / 1000)) as connection:
            connection.request(
                "POST" if body is not None else "GET", path, body, {"Content-Type": "application/json"}
            )
            response = connection.getresponse()
            if response.status != 200:
                raise ProviderError(f"{path} returned HTTP {response.status}")
            content = response.read(MAX_RESPONSE_BYTES + 1)
            if len(content) > MAX_RESPONSE_BYTES:
                raise ProviderError("oversized provider response")
            decoded = json.loads(content)
            if not isinstance(decoded, dict) or "error" in decoded:
                raise ProviderError("invalid provider response")
            return decoded
    except TimeoutError:
        raise
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        raise ProviderError(f"local inference unavailable at {path}") from exc


def resolve(spec: str) -> Model:
    name, _, effort = spec.partition("@")
    if not name or "cloud" in name.lower():
        raise ProviderError("only locally stored model names are allowed")
    try:
        version = _request("/api/version", 5000)["version"]
        matches = [row for row in _request("/api/tags", 5000)["models"] if row["name"] == name]
        if len(matches) != 1 or matches[0].get("remote_model") or matches[0].get("remote_host"):
            raise ProviderError("model must be installed locally with an explicit tag")
        info = _request("/api/show", 10000, {"model": name})
        if info.get("remote_model") or info.get("remote_host") or "completion" not in info["capabilities"]:
            raise ProviderError("not an installed local completion model")
        return Model(name, matches[0]["digest"], effort or "default", f"ollama/{version}")
    except (KeyError, TypeError) as exc:
        raise ProviderError("cannot verify installed model") from exc


def infer(request: Query, remaining_ms: int) -> Output:
    model = request.actor
    payload = {
        "model": model.name,
        "stream": False,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": encode(request.context)},
        ],
        "format": request.schema,
        "options": {
            "temperature": 0.2,
            "seed": request.seed,
            "num_ctx": CONTEXT,
            "num_predict": request.token_limit,
        },
    }
    if model.effort != "default":
        payload["think"] = {"on": True, "off": False}.get(model.effort, model.effort)
    result = _request("/api/chat", remaining_ms, payload)
    try:
        if (
            result["model"] != model.name
            or result["done"] is not True
            or result["message"]["role"] != "assistant"
        ):
            raise ProviderError("model identity or response mismatch")
        return Output(
            result["message"]["content"],
            result["prompt_eval_count"],
            result["eval_count"],
            result["done_reason"],
            ceil(result.get("load_duration", 0) / 1_000_000),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("incomplete inference receipt") from exc
