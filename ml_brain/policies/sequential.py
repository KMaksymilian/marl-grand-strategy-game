"""Immutable views of the exact actor-local packet cursor for sequential policies."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace

from ..contracts import CandidateValue, DecisionContext, NationChoice, NationObservation, Role, SettlementObservation
from .candidates import CandidatePacket, InvalidChoiceError
from .numeric import Head, Selection
from .rl import NumericActionSpace


def _snapshot(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class DecisionState:
    """Opening resources and limits plus ordered reservations, without any live packet references."""

    role: Role
    actor_id: int
    observation: str
    candidates: str
    head: Head
    remaining_commands: int
    remaining_turns: int | None
    commands: tuple[str, ...] = ()
    history: tuple[Selection, ...] = ()


@dataclass(frozen=True)
class Decision:
    state: DecisionState
    action: Selection
    forced: bool

    @property
    def raw_value(self) -> CandidateValue:
        head = self.action.head
        return head.stage.options[head.local_index(self.action.index)]

    @property
    def stop(self) -> bool:
        return self.action.head.stage.parameter == "type" and self.raw_value == "stop"


def _opening(packet: CandidatePacket, observation: NationObservation | SettlementObservation,
             context: DecisionContext, remaining_turns: int | None) -> DecisionState:
    stage = packet.stage
    if stage is None:
        raise InvalidChoiceError("sequential decisions require a positive command limit")
    return DecisionState(
        context.role, context.entity_id, _snapshot(observation), _snapshot(context.candidates),
        Head(stage), context.command_limit, remaining_turns,
    )


def initial_state(observation: NationObservation | SettlementObservation, context: DecisionContext,
                  remaining_turns: int | None) -> DecisionState:
    """Construct the next bootstrap state without asking the policy to act."""
    return _opening(CandidatePacket(observation, context), observation, context, remaining_turns)


def build_packet(
    observation: NationObservation | SettlementObservation,
    context: DecisionContext,
    remaining_turns: int | None,
    select_action: Callable[[DecisionState], int],
    *,
    max_decisions: int = 1024,
) -> tuple[NationChoice, tuple[Decision, ...]]:
    """Use the exact MaskedAgent domains and emit replay_trace-compatible selections."""
    packet = CandidatePacket(observation, context)
    state = _opening(packet, observation, context, remaining_turns)
    decisions = []
    while True:
        if len(decisions) >= max_decisions:
            # Never submit the prefix of an unfinished compound action.
            raise InvalidChoiceError("packet decision budget exhausted")
        head = state.head
        valid = head.valid_indices
        forced = len(valid) == 1
        position = valid[0] if forced else NumericActionSpace._selected_index(select_action(state), head.width)
        decision = Decision(state, Selection(head, position), forced)
        # raw_value checks sparse holes and keeps exact domain units (e.g. rate_bits).
        packet.choose(decision.raw_value)
        decisions.append(decision)
        stage = packet.stage
        if stage is None:
            return packet.choice(), tuple(decisions)
        commands = state.commands
        if stage.parameter == "type":
            commands = tuple(_snapshot(action) for action in packet.choice().get("actions", ()))
        state = replace(
            state, head=Head(stage), commands=commands, history=(*state.history, decision.action),
            remaining_commands=context.command_limit - len(commands),
        )
