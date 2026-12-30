"""Agent inputs, outputs, and model-backed implementations for each role."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ..backends.base import CandidateModelBackend, ModelBackend, ModelReply
from ml_brain.encoding.language_models.codec import DecisionCodec
from ml_brain.connection.contracts import DecisionContext, NationChoice, NationObservation, SettlementChoice, SettlementObservation


class NationAgent(Protocol):
    """Choose from one nation's opening observation."""

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice:
        """Return the nation's choice for the supplied observation and turn context."""
        ...


class SettlementAgent(Protocol):
    """Choose from one settlement's opening observation."""

    def decide(
        self, observation: SettlementObservation, context: DecisionContext
    ) -> SettlementChoice:
        """Return the settlement's choice for the supplied observation and turn context."""
        ...


class BackendError(RuntimeError):
    """The provider failed to produce a reply."""


def _generate(
    backend: ModelBackend,
    codec: DecisionCodec,
    observation: NationObservation | SettlementObservation,
    context: DecisionContext,
    on_reply: Callable[[ModelReply], None] | None,
) -> str:
    """Request a model reply before the deadline, record it if requested, and raise on provider failure."""
    reply = backend.generate(codec.build_prompt(observation, context), context.deadline)
    if on_reply is not None:
        on_reply(reply)
    if reply.status == "timeout":
        raise TimeoutError("provider deadline elapsed")
    if reply.status != "ok":
        raise BackendError(f"provider returned {reply.status}")
    return reply.text


@dataclass(frozen=True)
class NationModelAgent:
    backend: ModelBackend | CandidateModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(
        self, observation: NationObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> NationChoice:
        """Generate a model reply and decode it against the nation's allowed actions."""
        if isinstance(self.backend, CandidateModelBackend):
            return self.backend.decide_candidates(observation, context, on_reply=on_reply)
        text = _generate(self.backend, self.codec, observation, context, on_reply)
        if context.candidates is not None:
            return self.codec.decode_candidates(text, observation, context)
        return self.codec.decode_nation(text, context.allowed_action_types)


@dataclass(frozen=True)
class SettlementModelAgent:
    backend: ModelBackend | CandidateModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(
        self, observation: SettlementObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> SettlementChoice:
        """Generate a model reply and decode it against the settlement's allowed actions."""
        if isinstance(self.backend, CandidateModelBackend):
            return self.backend.decide_candidates(observation, context, on_reply=on_reply)
        text = _generate(self.backend, self.codec, observation, context, on_reply)
        if context.candidates is not None:
            return self.codec.decode_candidates(text, observation, context)
        return self.codec.decode_settlement(text, context.allowed_action_types)
