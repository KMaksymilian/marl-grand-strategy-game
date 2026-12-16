"""Bounded full-faction proposals over the uncompressed V3 decision contract."""

from dataclasses import dataclass
from functools import cached_property
import json
from random import Random
from struct import pack, unpack

from ..contracts import (
    DecisionContext, NationDecision, NationObservation, SettlementDecision,
    SettlementObservation, TurnState,
)
from .candidates import CandidatePacket
from .reference import ReferenceNationAgent, ReferenceSettlementAgent

PROFILE = "faction-v2"
# Cross three nation profiles with three synchronized settlement profiles.
_LENGTHS = (0, 1, 5)
_EXCLUSIVE = (
    {"publish_market_offers", "clear_market_offers"},
    {"declare_war", "declare_embargo", "lift_embargo", "propose_treaty",
     "respond_to_proposal", "break_trade_agreement", "break_alliance"},
    {"enact_decree", "revoke_decree"},
    {"demolish", "upgrade", "set_building_workers", "set_building_recipe"},
)


@dataclass(frozen=True)
class Faction:
    nation: NationObservation
    settlements: dict[int, SettlementObservation]
    contexts: tuple[DecisionContext, ...]
    turn_limit: int
    p0: int


@dataclass(frozen=True)
class Plan:
    nation: NationDecision
    settlements: tuple[SettlementDecision, ...]

    @cached_property
    def key(self) -> str:
        # Sort actors, preserve command order within each packet.
        return json.dumps([
            [self.nation.nation_id, self.nation.actions],
            sorted((d.settlement_id, d.actions) for d in self.settlements),
        ], sort_keys=True, separators=(",", ":"), allow_nan=False)


def faction(state: TurnState, nation_id: int, p0: int) -> Faction:
    contract = state.decision_contract
    if contract is None or (contract.version, contract.command_limit) != (3, 5):
        raise ValueError("faction-v2 requires V3 and five commands per actor")
    nation = state.nation_observations[nation_id]
    ids = sorted(row["settlement_id"] for row in nation["settlements"])
    contexts = (DecisionContext(
        state.turn, nation_id, "nation", state.nation_action_types, 0, float("inf"),
        5, contract.nations[nation_id], 3,
    ), *(DecisionContext(
        state.turn, i, "settlement", state.settlement_action_types, 0, float("inf"),
        5, contract.settlements[i], 3,
    ) for i in ids))
    return Faction(nation, {i: state.settlement_observations[i] for i in ids},
                   contexts, state.turn_limit, p0)


def _parameter(stage, index, packet):
    options = stage.options
    if stage.parameter == "more":
        if not packet.items and "add" in options:
            return "add"
        return options[0]
    if stage.parameter == "rate_bits":
        rate = (index % 5) * 0.25
        bits = unpack(">I", pack(">f", rate))[0]
        if bits in options:
            return bits
    # Keep offers and transfers small even for unsigned 64-bit domains.
    if stage.parameter in ("units", "gold", "amount", "price_per_unit"):
        value = 1 + index % 5
        return value if value in options else options[0]
    return options[index % len(options)]


def _funded_route(town, command):
    """Conservative opening filter. Rust still resolves competing reservations."""
    if not any(p["settlement_id"] == command["receiver_id"] and p["trade_allowed"]
               for p in town["trade_partners"]):
        return False
    gold = town["gold"]
    for offer in command["offers"]:
        if offer["side"] == "buy":
            gold -= offer["units"] * offer["price_per_unit"]
        elif town["inventory"]["stored"].get(offer["resource"], 0) < offer["units"]:
            return False
    return gold >= 0


def _packet(observation, context, profile):
    if not profile:
        return ()
    packet = CandidatePacket(observation, context)
    used = set()
    for step in range(_LENGTHS[profile]):
        stage = packet.stage
        if stage is None:
            break
        available = [k for k in stage.options if k != "stop" and k not in used]
        if not available:
            break
        index = profile - 1 + step + observation["turn"]
        kind = available[index % len(available)]
        used.update(next((group for group in _EXCLUSIVE if kind in group), {kind}))
        packet.choose(kind)
        while (stage := packet.stage) is not None and stage.parameter != "type":
            try:
                stage.options[0]
            except IndexError:
                # A dead branch cannot emit a partially parameterized command.
                return ()
            packet.choose(_parameter(stage, index, packet))
    return tuple(a for a in packet.choice().get("actions", ())
                 if a["type"] != "order_caravan" or _funded_route(observation, a))


def _combine(view, decide):
    nation, *settlements = view.contexts
    return Plan(
        NationDecision(nation.entity_id, decide(view.nation, nation)),
        tuple(SettlementDecision(c.entity_id, decide(view.settlements[c.entity_id], c))
              for c in settlements),
    )


def plans(view: Faction) -> tuple[Plan, ...]:
    unique = {}
    profiles = []
    for profile in range(len(_LENGTHS)):
        profiles.append(_combine(view, lambda obs, ctx: _packet(obs, ctx, profile)))
    for nation in profiles:
        for towns in profiles:
            plan = Plan(nation.nation, towns.settlements)
            unique.setdefault(plan.key, plan)
    return tuple(unique.values())


def reference(view: Faction) -> Plan:
    """Unrestricted heuristic baseline, capped at the same per-actor limit."""
    def decide(obs, ctx):
        agent = ReferenceNationAgent() if ctx.role == "nation" else ReferenceSettlementAgent()
        return tuple(agent.decide(obs, ctx).get("actions", ())[:ctx.command_limit])

    return _combine(view, decide)


class RandomAgent:
    def __init__(self, seed: int):
        self.rng = Random(seed)

    def choose(self, options: tuple[Plan, ...]) -> Plan:
        if not options:
            raise ValueError("expected at least the faction pass")
        return self.rng.choice(tuple({p.key: p for p in options}.values()))
