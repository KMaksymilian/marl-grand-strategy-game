"""Role-specific views and messages for the dual-role Rust turn contract."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NotRequired, TypedDict, cast

JsonObject = dict[str, Any]
Action = Mapping[str, Any]
Role = Literal["nation", "settlement"]


class OwnedSettlementObservation(TypedDict):
    settlement_id: int
    province_id: int
    population: int
    gold: int
    conquest_turns: int
    under_attack: bool
    garrison: int
    free_capacity: int


class ForeignSettlementObservation(TypedDict):
    settlement_id: int
    province_id: int
    nation_id: int


class NationObservation(TypedDict):
    turn: int
    nation_id: int
    capital: int
    capital_loss_turns: int
    tax_rate: float
    war_weariness: int
    treasury: int
    stock: dict[str, int]
    stock_total: int
    stock_capacity: int
    settlements: list[OwnedSettlementObservation]
    other_nations: list[int]
    foreign_settlements: NotRequired[list[ForeignSettlementObservation]]
    decrees: JsonObject
    diplomacy: JsonObject
    military: JsonObject
    troops: list[JsonObject]
    last_turn: JsonObject | None


class NationPolicyObservation(TypedDict):
    nation_id: int
    tax_rate: float
    capital: int
    is_capital: bool
    active_decrees: list[str]
    at_war_with: list[int]


class SettlementObservation(TypedDict):
    turn: int
    settlement_id: int
    province_id: int
    population: int
    happiness: NotRequired[float]
    gold: int
    inventory: JsonObject
    passive_building_effects: JsonObject
    workforce: JsonObject
    needs_per_turn: dict[str, int]
    buildings: list[JsonObject]
    projects: list[JsonObject]
    next_project_id: int | None
    trade: JsonObject
    last_turn: JsonObject | None
    # Buildable tiles can carry a commute_multiplier in [0, 1]. Missing means unknown.
    territory: list[JsonObject]
    trade_partners: list[JsonObject]
    building_types: list[JsonObject]
    nation: NationPolicyObservation
    troops: list[JsonObject]


class ActionsChoice(TypedDict):
    kind: Literal["actions"]
    actions: list[Action]


class AbstainChoice(TypedDict):
    kind: Literal["abstain"]


NationChoice = ActionsChoice | AbstainChoice
SettlementChoice = ActionsChoice | AbstainChoice


@dataclass(frozen=True)
class DecisionContext:
    turn: int
    entity_id: int
    role: Role
    allowed_action_types: tuple[str, ...]
    policy_seed: int
    deadline: float


@dataclass(frozen=True)
class NationDecision:
    nation_id: int
    actions: Sequence[Action]


@dataclass(frozen=True)
class SettlementDecision:
    settlement_id: int
    actions: Sequence[Action]


class AppliedOutcome(TypedDict):
    status: Literal["applied"]
    effect: JsonObject


class RejectedOutcome(TypedDict):
    status: Literal["rejected"]
    error: JsonObject


class ActionResult(TypedDict):
    index: int
    kind: str
    outcome: AppliedOutcome | RejectedOutcome


@dataclass(frozen=True)
class NationDecisionResult:
    nation_id: int
    results: tuple[ActionResult, ...]


@dataclass(frozen=True)
class SettlementDecisionResult:
    settlement_id: int
    results: tuple[ActionResult, ...]


class OwnerChange(TypedDict):
    settlement_id: int
    from_nation_id: int
    to_nation_id: int


class Lifecycle(TypedDict):
    owner_changes: list[OwnerChange]
    extinct_nation_ids: list[int]


@dataclass(frozen=True)
class TurnRequest:
    turn: int
    nation_decisions: Sequence[NationDecision]
    settlement_decisions: Sequence[SettlementDecision]


@dataclass(frozen=True)
class TurnState:
    turn: int
    turn_limit: int
    episode_ended: bool
    nation_observations: dict[int, NationObservation]
    settlement_observations: dict[int, SettlementObservation]
    nation_action_types: tuple[str, ...]
    settlement_action_types: tuple[str, ...]


@dataclass(frozen=True)
class TurnResponse:
    state: TurnState
    nation_decisions: tuple[NationDecisionResult, ...]
    settlement_decisions: tuple[SettlementDecisionResult, ...]
    lifecycle: Lifecycle


@dataclass(frozen=True)
class _OpeningState:
    """Keep only the fields needed to correlate a reply with its opening."""

    turn: int
    turn_limit: int
    nation_ids: frozenset[int]
    settlement_owners: dict[int, int]
    nation_action_types: tuple[str, ...]
    settlement_action_types: tuple[str, ...]

    @classmethod
    def from_state(cls, state: TurnState) -> "_OpeningState":
        """Capture the actor IDs, ownership, and action types needed to validate a later turn response."""
        return cls(
            state.turn,
            state.turn_limit,
            frozenset(state.nation_observations),
            {
                actor_id: observation["nation"]["nation_id"]
                for actor_id, observation in state.settlement_observations.items()
            },
            state.nation_action_types,
            state.settlement_action_types,
        )


def _object(value: Any) -> JsonObject:
    """Require a JSON object and return it for field validation."""
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def _array(value: Any) -> list[Any]:
    """Require a JSON array and return its entries for validation."""
    if not isinstance(value, list):
        raise ValueError("expected a JSON array")
    return value


def _uint(value: Any, bits: int = 64) -> int:
    """Check that the value is an integer within the specified unsigned bit range."""
    if type(value) is not int or not 0 <= value < 2**bits:
        raise ValueError(f"expected an unsigned {bits}-bit integer")
    return value


def _observations(value: Any, actor_key: str, turn: int) -> dict[int, JsonObject]:
    """Validate observation actor IDs and turn numbers and return observations sorted by actor ID."""
    observations = {}
    for key, entry in _object(value).items():
        actor_id = _uint(int(key), 32)
        observation = _object(entry)
        if str(actor_id) != key or _uint(observation[actor_key], 32) != actor_id:
            raise ValueError("observation actor ID does not match its map key")
        if _uint(observation["turn"]) != turn:
            raise ValueError("observation turn does not match the state")
        observations[actor_id] = observation
    return dict(sorted(observations.items()))


def _action_types(value: Any) -> tuple[str, ...]:
    """Return the advertised action type names in order after validating their uniqueness."""
    types = _array(value)
    if any(not isinstance(kind, str) or not kind for kind in types) or len(set(types)) != len(types):
        raise ValueError("expected distinct action type names")
    return tuple(types)


def _decode_state(value: Any) -> TurnState:
    """Validate a bridge state payload and assemble typed observations for both roles."""
    state = _object(value)
    if state.keys() != {
        "turn", "turn_limit", "episode_ended", "nation_observations",
        "settlement_observations", "nation_action_types", "settlement_action_types",
    }:
        raise ValueError("unexpected turn state fields")
    turn = _uint(state["turn"])
    turn_limit = _uint(state["turn_limit"])
    ended = state["episode_ended"]
    if type(ended) is not bool or ended != (turn >= turn_limit):
        raise ValueError("episode status does not match the turn limit")
    nations = _observations(state["nation_observations"], "nation_id", turn)
    settlements = _observations(state["settlement_observations"], "settlement_id", turn)
    for nation in nations.values():
        _uint(nation["treasury"])
        _array(nation["settlements"])
    for settlement in settlements.values():
        _uint(settlement["gold"])
        if _uint(_object(settlement["nation"])["nation_id"], 32) not in nations:
            raise ValueError("settlement owner is absent from the nation observations")
    return TurnState(
        turn, turn_limit, ended,
        cast(dict[int, NationObservation], nations),
        cast(dict[int, SettlementObservation], settlements),
        _action_types(state["nation_action_types"]),
        _action_types(state["settlement_action_types"]),
    )


def _result_items(
    value: Any,
    actor_key: str,
    submitted: list[tuple[int, Sequence[Action]]],
    opening_actors: Collection[int],
) -> list[tuple[int, tuple[ActionResult, ...]]]:
    """Match each returned actor and action result against its submitted decision."""
    actor_ids = {actor_id for actor_id, _ in submitted}
    if len(actor_ids) != len(submitted) or not actor_ids.issubset(opening_actors):
        raise ValueError(f"bridge accepted an invalid batch for {actor_key}")
    entries = _array(value)
    if len(entries) != len(submitted):
        raise ValueError(f"wrong number of decision results for {actor_key}")
    rows = []
    for entry, (actor_id, actions) in zip(entries, sorted(submitted, key=lambda row: row[0])):
        decision = _object(entry)
        if _uint(decision[actor_key], 32) != actor_id:
            raise ValueError(f"unexpected {actor_key} in result")
        items = _array(decision["results"])
        if len(items) != len(actions):
            raise ValueError(f"wrong number of action results for {actor_key} {actor_id}")
        for index, (entry, action) in enumerate(zip(items, actions)):
            result = _object(entry)
            if _uint(result["index"]) != index or result["kind"] != action["type"]:
                raise ValueError("action result does not match the submitted action")
            outcome = _object(result["outcome"])
            if outcome["status"] == "applied":
                tag = _object(outcome["effect"])["effect"]
            elif outcome["status"] == "rejected":
                tag = _object(outcome["error"])["reason"]
            else:
                raise ValueError("unknown action outcome status")
            if not isinstance(tag, str) or not tag:
                raise ValueError("action outcome has no effect or rejection reason")
        rows.append((actor_id, tuple(cast(list[ActionResult], items))))
    return rows


def _decode_lifecycle(value: Any, opening: _OpeningState, closing: _OpeningState) -> Lifecycle:
    """Validate ownership changes and extinct nations against the opening and closing observations."""
    lifecycle = _object(value)
    owners = _array(lifecycle["owner_changes"])
    for entry in owners:
        change = _object(entry)
        for key in ("settlement_id", "from_nation_id", "to_nation_id"):
            _uint(change[key], 32)
    extinct = [_uint(actor_id, 32) for actor_id in _array(lifecycle["extinct_nation_ids"])]
    expected_owners = []
    shared_ids = opening.settlement_owners.keys() & closing.settlement_owners.keys()
    for actor_id in sorted(shared_ids):
        previous = opening.settlement_owners[actor_id]
        current = closing.settlement_owners[actor_id]
        if previous != current:
            expected_owners.append({
                "settlement_id": actor_id, "from_nation_id": previous, "to_nation_id": current,
            })
    if owners != expected_owners or extinct != sorted(opening.nation_ids - closing.nation_ids):
        raise ValueError("lifecycle does not match the opening and closing observations")
    return cast(Lifecycle, lifecycle)


def _decode_step(
    value: Any, request: TurnRequest, opening: _OpeningState,
) -> tuple[TurnResponse, _OpeningState]:
    """Validate the next turn, action outcomes, and lifecycle and return the confirmed response."""
    response = _object(value)
    state = _decode_state(response["state"])
    if (
        request.turn != opening.turn
        or opening.turn >= opening.turn_limit
        or state.turn != opening.turn + 1
        or state.turn_limit != opening.turn_limit
        or state.nation_action_types != opening.nation_action_types
        or state.settlement_action_types != opening.settlement_action_types
    ):
        raise ValueError("step returned an unexpected closing state")
    nations = _result_items(
        response["nation_decisions"],
        "nation_id",
        [(row.nation_id, row.actions) for row in request.nation_decisions],
        opening.nation_ids,
    )
    settlements = _result_items(
        response["settlement_decisions"],
        "settlement_id",
        [(row.settlement_id, row.actions) for row in request.settlement_decisions],
        opening.settlement_owners.keys(),
    )
    closing = _OpeningState.from_state(state)
    result = TurnResponse(
        state,
        tuple(NationDecisionResult(actor_id, results) for actor_id, results in nations),
        tuple(SettlementDecisionResult(actor_id, results) for actor_id, results in settlements),
        _decode_lifecycle(response["lifecycle"], opening, closing),
    )
    return result, closing
