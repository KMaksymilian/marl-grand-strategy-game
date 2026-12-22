"""Immutable views of the exact actor-local packet cursor for sequential policies."""

import json
from time import perf_counter_ns
from collections.abc import Callable
from dataclasses import dataclass, replace

from ..contracts import CandidateValue, DecisionContext, NationChoice, NationObservation, Role, SettlementObservation
from .candidates import InvalidChoiceError
from .discretization import DomainConfig, policy_packet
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
    domains: DomainConfig | None = None
    available_gold: int | None = None
    available_stock: tuple[tuple[str, int], ...] = ()
    raw_count: int | None = None
    policy_count: int | None = None


@dataclass(frozen=True)
class Decision:
    state: DecisionState
    action: Selection
    forced: bool

    @property
    def environment_forced(self) -> bool:
        return self.forced if self.state.raw_count is None else self.state.raw_count == 1

    @property
    def raw_value(self) -> CandidateValue:
        head = self.action.head
        return head.stage.options[head.local_index(self.action.index)]

    @property
    def stop(self) -> bool:
        return self.action.head.stage.parameter == "type" and self.raw_value == "stop"


def _domain(packet, observation, domains):
    stage = packet.stage
    raw = getattr(packet, "raw", packet)
    gold, stock = raw.nation_budget()
    if domains is None:
        return dict(head=Head(stage), available_gold=gold, available_stock=stock)
    raw = raw.stage
    return dict(head=Head(domains.project(packet, observation)), domains=domains,
                available_gold=gold, available_stock=stock,
                raw_count=len(raw.options), policy_count=len(stage.options))


def _opening(packet, observation: NationObservation | SettlementObservation,
             context: DecisionContext, remaining_turns: int | None, *, domains: DomainConfig | None = None) -> DecisionState:
    stage = packet.stage
    if stage is None:
        raise InvalidChoiceError("sequential decisions require a positive command limit")
    return DecisionState(
        context.role, context.entity_id, _snapshot(observation), _snapshot(context.candidates),
        remaining_commands=context.command_limit, remaining_turns=remaining_turns,
        **_domain(packet, observation, domains),
    )


def initial_state(observation: NationObservation | SettlementObservation, context: DecisionContext,
                  remaining_turns: int | None, *, domains: DomainConfig | None = None) -> DecisionState:
    """Construct the next bootstrap state without asking the policy to act."""
    packet = policy_packet(observation, context, domains.space if domains else None)
    return _opening(packet, observation, context, remaining_turns, domains=domains)


def build_packet(
    observation: NationObservation | SettlementObservation,
    context: DecisionContext,
    remaining_turns: int | None,
    select_action: Callable[[DecisionState], int],
    *,
    domains: DomainConfig | None = None,
    max_decisions: int = 1024,
    measure_domain: Callable[[int], None] | None = None,
) -> tuple[NationChoice, tuple[Decision, ...]]:
    """Use the exact MaskedAgent domains and emit replay_trace-compatible selections."""
    start = perf_counter_ns()
    packet = policy_packet(observation, context, domains.space if domains else None)
    state = _opening(packet, observation, context, remaining_turns, domains=domains)
    if measure_domain is not None:
        measure_domain(perf_counter_ns() - start)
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
        start = perf_counter_ns()
        packet.choose(decision.raw_value)
        decisions.append(decision)
        stage = packet.stage
        if stage is None:
            if measure_domain is not None:
                measure_domain(perf_counter_ns() - start)
            return packet.choice(), tuple(decisions)
        commands = state.commands
        if stage.parameter == "type":
            commands = tuple(_snapshot(action) for action in packet.choice().get("actions", ()))
        state = replace(
            state, **_domain(packet, observation, domains), commands=commands, history=(*state.history, decision.action),
            remaining_commands=context.command_limit - len(commands),
        )
        if measure_domain is not None:
            measure_domain(perf_counter_ns() - start)
