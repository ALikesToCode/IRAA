"""Discover local model capabilities without pulling weights or starting inference."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from . import ollama
from .domain import digest, encode
from .protocol import EFFORTS, Model
from .transport import ProviderError


@dataclass(frozen=True)
class Entry:
    name: str
    sha256: str
    status: str
    capabilities: tuple[str, ...] = ()
    efforts: tuple[str, ...] = ()
    default: str = "default"
    alias_of: str | None = None


@dataclass(frozen=True)
class Inventory:
    version: str
    entries: tuple[Entry, ...]
    all_efforts: bool

    def models(self) -> tuple[Model, ...]:
        return tuple(
            Model(row.name, row.sha256, effort, f"ollama/{self.version}")
            for row in self.entries
            if row.status == "completion"
            for effort in (row.efforts if self.all_efforts else (row.default,))
        )

    def document(self) -> dict:
        data = {"format": "iraa-local/1", **asdict(self), "selected": [m.label for m in self.models()]}
        return {**data, "sha256": digest(data)}

    @classmethod
    def parse(cls, data: dict) -> Inventory:
        try:
            entries = tuple(
                Entry(
                    **(row | {"capabilities": tuple(row["capabilities"]), "efforts": tuple(row["efforts"])})
                )
                for row in data["entries"]
            )
            spec = cls(data["version"], entries, data["all_efforts"])
            if type(spec.all_efforts) is not bool or encode(spec.document()) != encode(data):
                raise ValueError("local inventory changed")
            return spec
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("invalid local inventory") from exc


def _effort(value: object) -> str:
    if type(value) is bool:
        return "on" if value else "off"
    if isinstance(value, str) and value in EFFORTS:
        return value
    raise ValueError("unsupported reasoning level")


def _inspect(name: str, sha: str) -> Entry:
    try:
        info = ollama._request("/api/show", 10_000, {"model": name})
    except (ProviderError, TimeoutError):
        return Entry(name, sha, "unavailable")
    if info.get("remote_model") or info.get("remote_host"):
        return Entry(name, sha, "remote")
    flags = info.get("capabilities")
    if not isinstance(flags, list) or not all(isinstance(v, str) and v.isidentifier() for v in flags):
        return Entry(name, sha, "unknown_capabilities")
    capabilities = tuple(sorted(set(flags)))
    if "completion" not in capabilities:
        status = "embedding" if "embedding" in capabilities else "unsupported"
        return Entry(name, sha, status, capabilities)
    # A thinking capability alone does not establish which levels the server accepts.
    thinking = info.get("thinking")
    if not thinking:
        return Entry(name, sha, "completion", capabilities, ("default",))
    try:
        levels = thinking["values"]
        if not isinstance(levels, list) or not levels:
            raise ValueError("no advertised levels")
        efforts = tuple(dict.fromkeys(_effort(v) for v in levels))
        default = _effort(thinking["default"])
        if default not in efforts:
            raise ValueError("unlisted default")
    except (KeyError, TypeError, ValueError):
        return Entry(name, sha, "unknown_efforts", capabilities)
    return Entry(name, sha, "completion", capabilities, efforts, default)


def discover(all_efforts: bool = False) -> Inventory:
    version = ollama._request("/api/version", 5_000).get("version")
    models = ollama._request("/api/tags", 5_000).get("models")
    if not isinstance(version, str) or not re.fullmatch(r"[\w.+-]{1,80}", version):
        raise ProviderError("missing Ollama version")
    if not isinstance(models, list) or not all(isinstance(m, dict) for m in models):
        raise ProviderError("invalid Ollama catalog")
    tagged = {}
    for row in models:
        name, sha = row.get("name"), row.get("digest")
        if not isinstance(name, str) or not isinstance(sha, str) or name in tagged:
            raise ProviderError("missing or repeated Ollama model identity")
        Model(name, sha, "default", f"ollama/{version}")
        tagged[name] = row
    entries = []
    seen = {}
    for name, row in sorted(tagged.items()):
        sha = row["digest"]
        if "cloud" in name.lower() or row.get("remote_host") or row.get("remote_model"):
            entry = Entry(name, sha, "remote")
        elif sha in seen:
            entry = Entry(name, sha, "alias", alias_of=seen[sha])
        else:
            entry = _inspect(name, sha)
            if entry.status in ("completion", "embedding"):
                seen[sha] = name
        entries.append(entry)
    return Inventory(version, tuple(entries), all_efforts)
