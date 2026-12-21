"""Embedding identities and the two supported batch envelopes. No chat permissions are reused."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import endpoint, local_models, ollama
from ..domain import digest
from ..protocol import Model
from ..transport import ProviderError

DEADLINE_MS = 60_000


@dataclass(frozen=True)
class Encoder:
    name: str
    reported: str
    backend: str
    sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.backend, str) or not self.backend.startswith(("ollama/", "embeddings/")):
            raise ValueError("invalid embedding backend")
        for name in (self.name, self.reported):
            Model(name, self.sha256, "default", self.backend)


def installed() -> tuple[Encoder, ...]:
    inventory = local_models.discover()
    return tuple(
        Encoder(entry.name, entry.name, f"ollama/{inventory.version}", entry.sha256)
        for entry in inventory.entries
        if entry.status in ("completion", "embedding") and "embedding" in entry.capabilities
    )


@dataclass(frozen=True)
class Profile:
    service: endpoint.Endpoint
    actors: tuple[Encoder, ...]

    @classmethod
    def read(cls, path: Path) -> Profile:
        data = endpoint.configuration(path, {"models", "reported_models"})
        service = endpoint.Endpoint.parse(data)
        names, aliases = data.get("models"), data.get("reported_models", {})
        if (
            not isinstance(names, list)
            or not 1 <= len(names) <= 100
            or not all(isinstance(n, str) for n in names)
        ):
            raise ValueError("an embedding profile needs a list of model IDs")
        if not isinstance(aliases, dict) or not aliases.keys() <= set(names):
            raise ValueError("use reported IDs only for listed embedding models")
        backend = f"embeddings/{service.public['location']}/{service.name}"
        actors = tuple(
            Encoder(
                name,
                aliases.get(name, name),
                backend,
                digest([service.public, name, aliases.get(name, name)]),
            )
            for name in names
        )
        if len({a.reported for a in actors}) != len(actors):
            raise ValueError("expected distinct embedding identities")
        return cls(service, actors)


def select(available: tuple[Encoder, ...], names: list[str] | None) -> tuple[Encoder, ...]:
    if not available:
        raise ValueError("no embedding models available")
    if names is None:
        return available
    by_name = {a.name: a for a in available}
    if not names or len(set(names)) != len(names) or not set(names) <= by_name.keys():
        raise ValueError("choose distinct available embedding models")
    return tuple(by_name[name] for name in names)


@dataclass(frozen=True)
class Batch:
    model: str
    tokens: int
    vectors: list

    def __post_init__(self) -> None:
        if type(self.tokens) is not int or self.tokens < 0:
            raise ValueError("expected measured embedding usage")


def _compatible(client: endpoint.Client, actor: Encoder, texts: list[str]) -> Batch:
    data = client.request(
        "/embeddings", DEADLINE_MS, {"model": actor.name, "encoding_format": "float", "input": texts}
    )
    rows = data["data"]
    if not isinstance(rows, list) or len(rows) != len(texts):
        raise ProviderError("unexpected embedding count")
    indexed = {}
    for row in rows:
        index = row["index"]
        if type(index) is not int or not 0 <= index < len(texts) or index in indexed:
            raise ProviderError("invalid embedding index")
        indexed[index] = row["embedding"]
    tokens = data["usage"]["prompt_tokens"]
    return Batch(data["model"], tokens, [indexed[i] for i in range(len(texts))])


@dataclass(frozen=True)
class Provider:
    client: endpoint.Client | None = None
    approved: tuple[Encoder, ...] = ()

    def check(self, actor: Encoder) -> None:
        if actor not in (self.approved if self.client else installed()):
            raise ValueError("embedding model or profile changed since freeze")

    def embed(self, actor: Encoder, texts: list[str]) -> Batch:
        try:
            if self.client:
                result = _compatible(self.client, actor, texts)
            else:
                data = ollama._request(
                    "/api/embed", DEADLINE_MS, {"model": actor.name, "input": texts, "truncate": False}
                )
                result = Batch(data["model"], data["prompt_eval_count"], data["embeddings"])
            if result.model != actor.reported:
                raise ProviderError("embedding response model mismatch")
            return result
        except (KeyError, TypeError, ValueError):
            raise ProviderError("malformed embedding receipt") from None
