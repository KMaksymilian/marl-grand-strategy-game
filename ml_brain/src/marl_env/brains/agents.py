"""Agent inputs, outputs, and model-backed implementations for each role."""

from dataclasses import dataclass, field
from typing import Protocol

from .backends.base import ModelBackend
from .codec import DecisionCodec
from .contracts import DecisionContext, NationChoice, NationObservation, SettlementChoice, SettlementObservation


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
) -> str:
    reply = backend.generate(codec.build_prompt(observation, context), context.deadline)
    if reply.status == "timeout":
        raise TimeoutError("provider deadline elapsed")
    if reply.status != "ok":
        raise BackendError(f"provider returned {reply.status}")
    return reply.text


@dataclass(frozen=True)
class NationModelAgent:
    backend: ModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice:
        text = _generate(self.backend, self.codec, observation, context)
        return self.codec.decode_nation(text, context.allowed_action_types)


@dataclass(frozen=True)
class SettlementModelAgent:
    backend: ModelBackend
    codec: DecisionCodec = field(default_factory=DecisionCodec)

    def decide(
        self, observation: SettlementObservation, context: DecisionContext
    ) -> SettlementChoice:
        text = _generate(self.backend, self.codec, observation, context)
        return self.codec.decode_settlement(text, context.allowed_action_types)
