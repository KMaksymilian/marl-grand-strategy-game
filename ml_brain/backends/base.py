"""Provider-independent model generation contracts for both agent roles."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class BackendIdentity:
    provider: str
    model: str
    revision: str | None = None
    settings: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class ModelRequest:
    prompt: str
    response_schema: Mapping[str, Any]
    prompt_version: int
    role: Literal["nation", "settlement"]
    policy_seed: int


@dataclass(frozen=True)
class ModelReply:
    text: str
    status: Literal["ok", "refused", "error", "timeout"] = "ok"
    elapsed_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None


class ModelBackend(Protocol):
    def generate(self, request: ModelRequest, deadline: float) -> ModelReply:
        """Generate one response by the absolute monotonic deadline."""
        ...

    def identity(self) -> BackendIdentity:
        """Return the provider, model, and settings used for inference."""
        ...

    def close(self) -> None:
        """Release resources used by the backend."""
        ...
