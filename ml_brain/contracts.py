"""Role-specific views and messages for the dual-role Rust turn contract."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from sys import maxsize
from typing import Any, Literal, NotRequired, TypedDict, cast

JsonObject = dict[str, Any]
Action = Mapping[str, Any]
Role = Literal["nation", "settlement"]
DECISION_CONTRACT_VERSION = 3
SUPPORTED_DECISION_CONTRACT_VERSIONS = (1, 2, DECISION_CONTRACT_VERSION)
DEFAULT_COMMAND_LIMIT = 4


class OwnedSettlementObservation(TypedDict):
    settlement_id: int
    province_id: int
    population: int
    gold: int
    conquest_turns: int
    under_attack: bool
    garrison: int
    free_capacity: int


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


class TradePartner(TypedDict):
    settlement_id: int
    province_id: int
    nation_id: int
    trade_allowed: bool
    # Share of every trade withheld from the buyer as customs duties: half
    # the relation's tariff for each nation, times its decree multiplier.
    tariff_rate: float


class SettlementObservation(TypedDict):
    economic_forecast: NotRequired[JsonObject]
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
    territory: list[JsonObject]
    trade_partners: list[TradePartner]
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


class ConstructionGroup(TypedDict):
    building_type: str
    sites: list[int]
    limit_group: NotRequired[str | None]


CandidateValue = str | int | bool


class ParameterValues(TypedDict):
    name: str
    values: list[CandidateValue]


class ParameterRange(TypedDict):
    name: str
    min: int
    max: int


ActionCandidates = dict[str, list[list[ParameterValues | ParameterRange]]]


class SettlementCandidates(TypedDict):
    construct: list[ConstructionGroup]
    construction_limits: dict[str, int]
    actions: NotRequired[ActionCandidates]
    caravan_slots: NotRequired[int]


class SubsidyCandidates(TypedDict):
    settlement_ids: list[int]
    gold_max: int


class NationCandidates(TypedDict):
    subsidize: SubsidyCandidates | None
    actions: NotRequired[ActionCandidates]


@dataclass(frozen=True)
class DecisionContract:
    version: int
    command_limit: int
    nations: dict[int, NationCandidates]
    settlements: dict[int, SettlementCandidates]


@dataclass(frozen=True)
class DecisionContext:
    turn: int
    entity_id: int
    role: Role
    allowed_action_types: tuple[str, ...]
    policy_seed: int
    deadline: float
    command_limit: int = DEFAULT_COMMAND_LIMIT
    candidates: NationCandidates | SettlementCandidates | None = None
    decision_contract_version: int = 1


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
    decision_contract: DecisionContract | None = None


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
    command_limit: int | None
    decision_contract_version: int | None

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
            state.decision_contract.command_limit if state.decision_contract is not None else None,
            state.decision_contract.version if state.decision_contract is not None else None,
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


def _ordered_ids(value: Any, bits: int) -> list[int]:
    ids = [_uint(item, bits) for item in _array(value)]
    if not ids or ids != sorted(set(ids)):
        raise ValueError("candidate IDs must be nonempty and strictly increasing")
    return ids


def _validate_action_candidates(value: Any, allowed: tuple[str, ...], builtin: str | None) -> None:
    for kind, raw_rows in _object(value).items():
        rows = _array(raw_rows)
        if kind == builtin or kind not in allowed or not rows:
            raise ValueError(f"unexpected action candidate group {kind}")
        signature = None
        for row in rows:
            fields = []
            for entry in _array(row):
                param = _object(entry)
                name = param.get("name")
                if type(name) is not str or not name or name == "type":
                    raise ValueError("invalid candidate parameter name")
                if param.keys() == {"name", "values"}:
                    values = _array(param["values"])
                    if not values:
                        raise ValueError("empty candidate enum")
                    kind_type = type(values[0])
                    if kind_type not in (str, int, bool) or any(type(item) is not kind_type for item in values):
                        raise ValueError("candidate enums require one scalar type")
                    if len(set(values)) != len(values):
                        raise ValueError("duplicate candidate enum values")
                elif param.keys() == {"name", "min", "max"}:
                    lower, upper = param["min"], param["max"]
                    if type(lower) is not int or type(upper) is not int or not 0 <= upper - lower < maxsize:
                        raise ValueError("invalid integer candidate range")
                    kind_type = int
                else:
                    raise ValueError("unexpected candidate parameter fields")
                fields.append((name, kind_type))
            if len({name for name, _ in fields}) != len(fields) or (signature is not None and fields != signature):
                raise ValueError("candidate rows must share the same ordered parameters and types")
            signature = fields


def _decode_nation_candidates(
    value: Any, observation: JsonObject, version: int, allowed: tuple[str, ...],
) -> NationCandidates:
    candidates = _object(value)
    fields = {"subsidize"} if version == 1 else {"subsidize", "actions"}
    if candidates.keys() != fields:
        raise ValueError("unexpected nation candidate fields")
    if version != 1:
        _validate_action_candidates(candidates["actions"], allowed, "subsidize" if version == 2 else None)
    if version == 3 and candidates["subsidize"] is not None:
        raise ValueError("version 3 requires the grouped subsidy domain")
    if candidates["subsidize"] is not None:
        subsidy = _object(candidates["subsidize"])
        if subsidy.keys() != {"settlement_ids", "gold_max"}:
            raise ValueError("unexpected subsidy candidate fields")
        ids = _ordered_ids(subsidy["settlement_ids"], 32)
        owned = {_uint(_object(row)["settlement_id"], 32) for row in observation["settlements"]}
        amount = _uint(subsidy["gold_max"], 32)
        if not set(ids) <= owned or amount == 0 or amount != min(observation["treasury"], 2**32 - 1):
            raise ValueError("subsidy candidates do not match the nation observation")
    return cast(NationCandidates, candidates)


def _decode_settlement_candidates(
    value: Any, observation: JsonObject, version: int, allowed: tuple[str, ...],
) -> SettlementCandidates:
    candidates = _object(value)
    fields = {"construct", "construction_limits"}
    if version != 1:
        fields.add("actions")
    if version == 3 and "caravan_slots" in candidates:
        fields.add("caravan_slots")
        _uint(candidates["caravan_slots"], 32)
    if candidates.keys() != fields:
        raise ValueError("unexpected settlement candidate fields")
    if version != 1:
        _validate_action_candidates(candidates["actions"], allowed, "construct")
    limits = _object(candidates["construction_limits"])
    for group, capacity in limits.items():
        if not group or (_uint(capacity, 32) == 0 and version != 3):
            raise ValueError("construction group capacity must be positive")
    types = {row["building_type"] for row in _array(observation["building_types"])}
    territory_size = len(_array(observation["territory"]))
    previous_type = ""
    for row in _array(candidates["construct"]):
        construction = _object(row)
        if construction.keys() - {"building_type", "sites", "limit_group"}:
            raise ValueError("unexpected construction candidate fields")
        kind = construction["building_type"]
        if not isinstance(kind, str) or kind <= previous_type or kind not in types:
            raise ValueError("construction types must be distinct, ordered, and observed")
        previous_type = kind
        sites = _ordered_ids(construction["sites"], 64)
        if sites[-1] >= territory_size:
            raise ValueError("construction site is outside the observed territory")
        group = construction.get("limit_group")
        if group is not None and (not isinstance(group, str) or group not in limits):
            raise ValueError("construction group capacity is missing")
    return cast(SettlementCandidates, candidates)


def _decode_decision_contract(
    value: Any, nations: dict[int, JsonObject], settlements: dict[int, JsonObject],
    nation_actions: tuple[str, ...], settlement_actions: tuple[str, ...],
) -> DecisionContract:
    contract = _object(value)
    if contract.keys() != {"version", "command_limit", "nations", "settlements"}:
        raise ValueError("unexpected decision contract fields")
    version = _uint(contract["version"], 32)
    if version not in SUPPORTED_DECISION_CONTRACT_VERSIONS:
        raise ValueError("unsupported decision contract version")
    nation_candidates = _object(contract["nations"])
    settlement_candidates = _object(contract["settlements"])
    if nation_candidates.keys() != {str(actor) for actor in nations} or settlement_candidates.keys() != {
        str(actor) for actor in settlements
    }:
        raise ValueError("candidate actors do not match the opening observations")
    return DecisionContract(
        version,
        _uint(contract["command_limit"], 32),
        {actor: _decode_nation_candidates(nation_candidates[str(actor)], row, version, nation_actions)
         for actor, row in nations.items()},
        {actor: _decode_settlement_candidates(settlement_candidates[str(actor)], row, version, settlement_actions)
         for actor, row in settlements.items()},
    )


def _decode_state(value: Any) -> TurnState:
    """Validate a bridge state payload and assemble typed observations for both roles."""
    state = _object(value)
    if state.keys() - {"decision_contract"} != {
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
    nation_actions = _action_types(state["nation_action_types"])
    settlement_actions = _action_types(state["settlement_action_types"])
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
        nation_actions,
        settlement_actions,
        _decode_decision_contract(state["decision_contract"], nations, settlements, nation_actions, settlement_actions)
        if "decision_contract" in state else None,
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
    closing = _OpeningState.from_state(state)
    if (
        request.turn != opening.turn
        or opening.turn >= opening.turn_limit
        or state.turn != opening.turn + 1
        or state.turn_limit != opening.turn_limit
        or state.nation_action_types != opening.nation_action_types
        or state.settlement_action_types != opening.settlement_action_types
        or closing.command_limit != opening.command_limit
        or closing.decision_contract_version != opening.decision_contract_version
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
    result = TurnResponse(
        state,
        tuple(NationDecisionResult(actor_id, results) for actor_id, results in nations),
        tuple(SettlementDecisionResult(actor_id, results) for actor_id, results in settlements),
        _decode_lifecycle(response["lifecycle"], opening, closing),
    )
    return result, closing
