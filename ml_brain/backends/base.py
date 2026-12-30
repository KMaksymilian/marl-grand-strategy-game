"""Provider-independent model generation contracts for both agent roles."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from ml_brain.connection.contracts import DecisionContext, NationChoice, NationObservation, SettlementObservation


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
class CallMetrics:
    """One dispatch. None denotes unavailable provider data, including pending calls."""

    strategy: str
    depth: int
    domain_size: int | None
    questions: int
    context_bytes: int
    request_bytes: int
    encode_s: float
    queue_s: float
    transport_s: float | None = None
    decode_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None


@dataclass(frozen=True)
class ModelReply:
    text: str
    status: Literal["ok", "refused", "error", "timeout", "pending"] = "ok"
    elapsed_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    model: str | None = None
    api_calls: int | None = None
    calls: tuple[CallMetrics, ...] = ()
    catalog_hit: bool | None = None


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


@runtime_checkable
class CandidateModelBackend(Protocol):
    """Model backend that consumes typed decision domains directly."""

    def decide_candidates(
        self, observation: NationObservation | SettlementObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> NationChoice:
        """Resolve a candidate packet, reporting dispatch progress and a final reply."""
        ...

    def identity(self) -> BackendIdentity:
        """Return the provider, model, and settings used for inference."""
        ...

    def close(self) -> None:
        """Release resources used by the backend."""
        ...
