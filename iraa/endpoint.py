"""Explicit service profiles and a bounded HTTP client for compatible APIs."""

from __future__ import annotations

import os
import re
from contextlib import closing
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

from .domain import digest, encode
from .protocol import decode
from .transport import ProviderError

MAX_REPLY = 2_000_000
_ROUTES = {"/models", "/chat/completions", "/embeddings"}


def configuration(path: Path, allowed: set[str]) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("use a regular profile file of at most 64 KiB")
    raw = decode(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not set(raw) <= {"name", "base_url", "auth"} | allowed:
        raise ValueError("invalid endpoint profile or unknown option, keep keys outside the profile")
    return raw


@dataclass(frozen=True)
class Endpoint:
    name: str
    base: str = field(repr=False)
    auth: bool

    @classmethod
    def parse(cls, data: dict) -> Endpoint:
        name, base = data.get("name"), data.get("base_url")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name):
            raise ValueError("choose a short lowercase provider name with letters, digits and underscores")
        if not isinstance(base, str) or not re.fullmatch(
            r"https?://(?:[a-zA-Z0-9.-]+|\[::1\])(?::[0-9]{1,5})?(?:/[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*)*/?",
            base,
        ):
            raise ValueError("expected an HTTP(S) origin and optional path without credentials or parameters")
        url = urlsplit(base)
        if not url.hostname or url.port == 0 or any(not part for part in url.hostname.split(".")):
            raise ValueError("invalid API address")
        local = url.hostname in {"127.0.0.1", "::1"}
        if not local and url.scheme != "https":
            raise ValueError("HTTP is restricted to numeric loopback addresses")
        auth = data.get("auth", not local)
        if type(auth) is not bool:
            raise ValueError("auth must be a boolean")
        return cls(name, base.rstrip("/"), auth)

    @property
    def local(self) -> bool:
        return urlsplit(self.base).hostname in {"127.0.0.1", "::1"}

    @property
    def public(self) -> dict:
        return {
            "name": self.name,
            "location": "loopback" if self.local else "hosted",
            "address_sha256": digest(self.base),
            "auth": self.auth,
        }

    def connect(self, trust_host: str | None) -> Client:
        # Never choose an address or load credentials from a saved benchmark.
        if (not self.local or self.auth or trust_host is not None) and trust_host != urlsplit(
            self.base
        ).netloc:
            raise ValueError("confirm this profile's exact host[:port] with --trust-host")
        key = None
        if self.auth:
            variable = f"IRAA_{self.name.upper()}_API_KEY"
            key = os.environ.get(variable)
            if not key or not re.fullmatch(r"[!-~]{1,8192}", key):
                raise ValueError(f"set a valid {variable} in the environment")
        return Client(self, key)


@dataclass(frozen=True)
class Client:
    endpoint: Endpoint
    key: str | None = field(repr=False)

    def request(self, route: str, timeout_ms: int, payload: dict | None = None) -> dict:
        if route not in _ROUTES or (route == "/models") != (payload is None) or timeout_ms <= 0:
            raise ValueError("invalid request path, method or deadline")
        url = urlsplit(self.endpoint.base)
        if not url.hostname:
            raise ValueError("missing service host")
        transport = HTTPSConnection if url.scheme == "https" else HTTPConnection
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        body = encode(payload).encode() if payload is not None else None
        try:
            with closing(transport(url.hostname, url.port, timeout=timeout_ms / 1000)) as connection:
                connection.request("POST" if body else "GET", url.path + route, body, headers)
                response = connection.getresponse()
                if response.status != 200:
                    raise ProviderError(f"service returned HTTP {response.status}")
                raw = response.read(MAX_REPLY + 1)
            if len(raw) > MAX_REPLY:
                raise ProviderError("oversized service response")
            data = decode(raw.decode("utf-8"))
            if not isinstance(data, dict) or data.get("error") is not None:
                raise ProviderError("invalid service response")
            if self.key and encode(self.key)[1:-1] in encode(data):
                raise ProviderError("service reflected a credential")
            return data
        except TimeoutError:
            raise TimeoutError("service deadline exceeded") from None
        except (OSError, HTTPException, ValueError, RecursionError):
            # Provider error bodies, URLs and exception chains can contain credentials.
            raise ProviderError("cannot read a valid service response") from None

    def models(self) -> list[str]:
        rows = self.request("/models", 15_000).get("data")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ProviderError("invalid model list")
        names = [row.get("id") for row in rows]
        if not all(isinstance(v, str) and v.isprintable() and 0 < len(v) <= 256 for v in names):
            raise ProviderError("missing or invalid service model ID")
        if len(set(names)) != len(names):
            raise ProviderError("ambiguous service model IDs")
        return sorted(names)
