"""Agent inputs, outputs, and model-backed implementations for each role."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ..backends.base import ModelBackend, ModelReply
from .codec import DecisionCodec
from ..contracts import DecisionContext, NationChoice, NationObservation, SettlementChoice, SettlementObservation


class NationAgent(Protocol):
    """Choose from one nation's opening observation."""

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice: ...


class SettlementAgent(Protocol):
    """Choose from one settlement's opening observation."""

    def decide(
        self, observation: SettlementObservation, context: DecisionContext
    ) -> SettlementChoice: ...


class BackendError(RuntimeError):
    """The provider failed to produce a reply."""


def _generate(
    backend: ModelBackend,
    codec: DecisionCodec,
    observation: NationObservation | SettlementObservation,
    context: DecisionContext,
    on_reply: Callable[[ModelReply], None] | None,
) -> str:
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
    backend: ModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(
        self, observation: NationObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> NationChoice:
        text = _generate(self.backend, self.codec, observation, context, on_reply)
        return self.codec.decode_nation(text, context.allowed_action_types)


@dataclass(frozen=True)
class SettlementModelAgent:
    backend: ModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(
        self, observation: SettlementObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> SettlementChoice:
        text = _generate(self.backend, self.codec, observation, context, on_reply)
        return self.codec.decode_settlement(text, context.allowed_action_types)
