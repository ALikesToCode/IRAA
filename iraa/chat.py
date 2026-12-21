"""Chat Completions profiles. A fixed request shape, exact response identity and no fallback."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

from . import endpoint
from .domain import digest, encode
from .protocol import Model, Query
from .transport import Output, ProviderError

_EFFORT = {"off": "none", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh"}


def _source() -> str:
    files = (Path(__file__), Path(endpoint.__file__))
    return digest({path.name: sha256(path.read_bytes()).hexdigest() for path in files})


def _identity(name: str) -> None:
    Model(name, "0" * 64, "default", "chat")


@dataclass(frozen=True)
class Recipe:
    name: str
    location: str
    address_sha256: str
    auth: bool
    output: str
    token_field: str
    seeded: bool
    reported_models: dict[str, str]
    source_sha256: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.name, str)
            or not re.fullmatch("[a-z][a-z0-9_]{0,39}", self.name)
            or self.location not in ("loopback", "hosted")
            or type(self.auth) is not bool
            or type(self.seeded) is not bool
            or self.output not in ("schema", "json", "prompt")
            or self.token_field not in ("max_tokens", "max_completion_tokens")
            or not isinstance(self.reported_models, dict)
            or not all(
                isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v)
                for v in (self.address_sha256, self.source_sha256)
            )
        ):
            raise ValueError("invalid chat settings")
        for name, reported in self.reported_models.items():
            _identity(name)
            _identity(reported)

    @classmethod
    def parse(cls, data: object) -> Recipe:
        try:
            if not isinstance(data, dict) or not data:
                raise ValueError("invalid chat manifest")
            return cls(**data)
        except TypeError:
            raise ValueError("invalid chat manifest") from None

    def resolve(self, label: str) -> Model:
        if not isinstance(label, str) or not label:
            raise ValueError("expected model name or name@effort")
        name, separator, effort = label.partition("@")
        if not separator:
            effort = "default"
        if effort != "default" and effort not in _EFFORT:
            raise ValueError("unsupported chat effort, use default, off, low, medium, high or xhigh")
        backend = f"chat/{self.location}/{self.name}/{self.output}"
        return Model(name, digest(["iraa-chat/1", asdict(self), name]), effort, backend)

    def check(self, actors: tuple[Model, ...]) -> None:
        if not actors or any(self.resolve(actor.label) != actor for actor in actors):
            raise ValueError("chat profile differs from frozen models")
        reported = {}
        for actor in actors:
            identity = self.reported_models.get(actor.name, actor.name)
            if reported.setdefault(identity, actor.name) != actor.name:
                raise ValueError("multiple requested names resolve to one reported model")


@dataclass(frozen=True)
class Profile:
    service: endpoint.Endpoint
    recipe: Recipe
    labels: tuple[str, ...]

    @classmethod
    def read(cls, path: Path) -> Profile:
        raw = endpoint.configuration(path, {"models", "reported_models", "seeded", "output", "token_field"})
        service = endpoint.Endpoint.parse(raw)
        recipe = Recipe(
            **service.public,
            output=raw.get("output", "schema"),
            token_field=raw.get("token_field", "max_completion_tokens"),
            seeded=raw.get("seeded", False),
            reported_models=raw.get("reported_models", {}),
            source_sha256=_source(),
        )
        labels = raw.get("models", [])
        if not isinstance(labels, list) or len(labels) > 100:
            raise ValueError("models must be a list of up to 100 settings")
        result = cls(service, recipe, tuple(labels))
        if labels:
            result.select(labels)
        return result

    def select(self, labels: list[str] | None) -> tuple[Model, ...]:
        actors = tuple(self.recipe.resolve(v) for v in (self.labels if labels is None else labels))
        if not actors or len(set(actors)) != len(actors):
            raise ValueError("select unique model settings or provide models for --configured")
        if self.labels and not set(actors) <= {self.recipe.resolve(v) for v in self.labels}:
            raise ValueError("model is outside the configured list")
        self.recipe.check(actors)
        return actors


def payload(recipe: Recipe, query: Query) -> dict:
    if recipe.resolve(query.actor.label) != query.actor:
        raise ValueError("unexpected actor for this chat profile")
    body = {
        "model": query.actor.name,
        "stream": False,
        "messages": [
            {"role": "system", "content": query.system},
            {"role": "user", "content": encode(query.context)},
        ],
        recipe.token_field: query.token_limit,
    }
    if recipe.seeded:
        body.update(seed=query.seed, temperature=0.2)
    if query.actor.effort != "default":
        body["reasoning_effort"] = _EFFORT[query.actor.effort]
    if recipe.output == "schema":
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "iraa_" + query.stage, "strict": True, "schema": query.schema},
        }
    elif recipe.output == "json":
        body["response_format"] = {"type": "json_object"}
    return body


def answer(data: dict, expected: str) -> Output:
    try:
        choices = data["choices"]
        if data["model"] != expected or not isinstance(choices, list) or len(choices) != 1:
            raise ProviderError("chat response identity or choice count mismatch")
        choice = choices[0]
        message, finish, usage = choice["message"], choice["finish_reason"], data["usage"]
        if not isinstance(message, dict) or message.get("role") != "assistant" or not isinstance(usage, dict):
            raise ProviderError("expected an assistant message with token usage")
        if finish not in ("stop", "length", "content_filter", "tool_calls", "function_call"):
            raise ProviderError("unrecognized chat finish reason")
        inputs, outputs = usage["prompt_tokens"], usage["completion_tokens"]
        if "total_tokens" in usage and (
            type(usage["total_tokens"]) is not int or usage["total_tokens"] != inputs + outputs
        ):
            raise ProviderError("inconsistent chat token counts")
        text = message.get("content")
        # Refusals and unrequested tool calls are observed protocol failures. Never execute a call.
        if (
            finish not in ("stop", "length")
            or message.get("refusal")
            or message.get("tool_calls")
            or message.get("function_call")
        ):
            text = ""
        if text is None and finish == "length":
            text = ""
        return Output(text, inputs, outputs, finish)
    except (KeyError, TypeError, ValueError, UnicodeError):
        raise ProviderError("invalid chat inference receipt") from None


@dataclass(frozen=True)
class Adapter:
    client: endpoint.Client
    recipe: Recipe

    def __post_init__(self) -> None:
        if any(getattr(self.recipe, k) != v for k, v in self.client.endpoint.public.items()):
            raise ValueError("connection does not match the frozen profile")

    def infer(self, query: Query, remaining_ms: int) -> Output:
        body = payload(self.recipe, query)
        reply = self.client.request("/chat/completions", remaining_ms, body)
        name = query.actor.name
        return answer(reply, self.recipe.reported_models.get(name, name))
