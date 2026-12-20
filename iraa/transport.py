"""Metered public channel. Reasoning traces, credentials and server error bodies stay out of evidence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .protocol import Query


class ProviderError(Exception):
    """The provider failed before returning a usable inference envelope."""


@dataclass(frozen=True)
class Output:
    text: str
    input_tokens: int
    output_tokens: int
    finish: str
    load_ms: int = 0

    def __post_init__(self) -> None:
        if (
            not isinstance(self.text, str)
            or len(self.text.encode()) > 131072
            or not isinstance(self.finish, str)
        ):
            raise ValueError("invalid visible text or finish reason")
        if any(type(n) is not int or n < 0 for n in (self.input_tokens, self.output_tokens, self.load_ms)):
            raise ValueError("invalid usage")


@dataclass(frozen=True)
class Turn:
    request_sha256: str
    elapsed_ms: int
    output: Output | None
    error: str | None = None

    def __post_init__(self) -> None:
        if type(self.elapsed_ms) is not int or self.elapsed_ms < 0:
            raise ValueError("invalid elapsed time")
        if (self.output is None) == (self.error is None) or self.error not in (
            None,
            "provider_error",
            "deadline",
        ):
            raise ValueError("expected exactly one response or transport error")


class Exchange(Protocol):
    def __call__(self, request: Query, remaining_ms: int) -> Turn: ...


type Infer = Callable[[Query, int], Output]
