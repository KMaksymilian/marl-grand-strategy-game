"""Deterministic closing-turn metrics for the dual-role bridge.

Material quantities use the same whole units as the simulation inventory. Fixed-basket fulfillment averages
the capped consumed/demand ratio of each material with positive demand at reset.
Resource maps are sparse. A material_series:<metric> scalar marks quantities
whose omitted material keys are zero. Explicitly missing values use JSON null
and an empty CSV cell.
Trade executions count at the host market. Returned cargo and released
reservations stay in the separately reported Rust trade_received quantity.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import ceil
from statistics import mean
from typing import Literal, TypedDict

from ml_brain.connection.contracts import (
    ActionResult, JsonObject, Lifecycle, NationObservation, Role, SettlementObservation, TurnResponse, TurnState,
)
from ml_brain.connection.orchestrator import ActorChoice, TurnIntent

METRIC_VERSION = 1
METRIC_COLUMNS = ("turn", "scope", "actor_id", "metric", "material", "value")
MATERIAL_SERIES_PREFIX = "material_series:"
Scope = Literal["nation", "settlement", "scenario", "operations"]
MetricValue = int | float | None
_CHOICE_STATUSES = ("unassigned", "abstain", "submitted", "timeout", "backend_error", "invalid_output")
_Choices = Mapping[tuple[Role, int], ActorChoice]
_Actions = Mapping[int, Sequence[ActionResult]]


class MetricRow(TypedDict):
    turn: int
    scope: Scope
    actor_id: int | None
    metric: str
    material: str | None
    value: MetricValue


@dataclass
class _Rows:
    sink: list[MetricRow]
    turn: int
    scope: Scope
    actor_id: int | None = None

    def add(self, metric: str, value: MetricValue, material: str | None = None) -> None:
        """Append one labeled metric value at the actor's current scope and closing turn."""
        self.sink.append(MetricRow(
            turn=self.turn, scope=self.scope, actor_id=self.actor_id,
            metric=metric, material=material, value=value,
        ))

    def scalars(self, entries: Mapping[str, MetricValue]) -> None:
        """Append material-independent metric values in their supplied order."""
        for metric, value in entries.items():
            self.add(metric, value)

    def materials(self, metric: str, values: Mapping[str, MetricValue], *, known: bool = True) -> None:
        """Append sorted material values and mark known series whose omitted materials represent zero."""
        if known:
            self.add(MATERIAL_SERIES_PREFIX + metric, 1)
        for material, value in sorted(values.items()):
            self.add(metric, value, material)


def _commands(rows: _Rows, actions: Sequence[ActionResult], prefix: str = "") -> None:
    """Count submission outcomes and rejection reasons, using zero rejection rate when no commands were sent."""
    rejected = Counter(
        action["outcome"]["error"]["reason"]
        for action in actions if action["outcome"]["status"] == "rejected"
    )
    count = sum(rejected.values())
    rows.scalars({
        prefix + "commands_submitted": len(actions),
        prefix + "commands_applied": len(actions) - count,
        prefix + "commands_rejected": count,
        prefix + "rejection_rate": count / len(actions) if actions else 0.0,
    })
    for reason, count in sorted(rejected.items()):
        rows.add(prefix + "command_rejection:" + reason, count)


def _percentile(samples: Sequence[float], percentile: float) -> float | None:
    """Return the nearest-rank percentile of recorded durations, or None for an empty sample."""
    return sorted(samples)[ceil(len(samples) * percentile) - 1] if samples else None


def _fulfillment(demand: Mapping[str, int], consumed: Mapping[str, int]) -> float:
    """Average each positive-demand material's consumed-to-demand ratio after capping it at one."""
    ratios = [
        min(consumed.get(product, 0), quantity) / quantity
        for product, quantity in demand.items()
        if quantity > 0
    ]
    return mean(ratios) if ratios else 0.0


@dataclass
class _SettlementTotals:
    production: Counter[str] = field(default_factory=Counter)
    trade: Counter[str] = field(default_factory=Counter)
    trade_count: int = 0
    current_fulfillment: list[float] = field(default_factory=list)
    fixed_fulfillment: dict[int, float] = field(default_factory=dict)
    associated_commands: dict[int, list[ActionResult]] = field(default_factory=dict)


def _choice_status(rows: _Rows, choice: ActorChoice | None) -> None:
    """Emit a zero or one for each choice status so every actor has the same series."""
    for status in _CHOICE_STATUSES:
        rows.add("choice:" + status, int(choice is not None and choice.status == status))


def _settlement_state(
    actor: _Rows, before: SettlementObservation | None, after: SettlementObservation | None,
) -> None:
    """Record settlement presence, ownership changes and closing demographics and finances."""
    opening_owner = before["nation"]["nation_id"] if before is not None else None
    actor.scalars({
        "present": int(after is not None),
        "opening_nation_id": opening_owner,
        "nation_id": after["nation"]["nation_id"] if after is not None else None,
        "owner_changed": int(opening_owner is not None and after is not None
                             and after["nation"]["nation_id"] != opening_owner),
        "population": after["population"] if after is not None else None,
        "population_change": (
            after["population"] - before["population"]
            if after is not None and before is not None else None
        ),
        "gold": after["gold"] if after is not None else None,
        "happiness": after.get("happiness") if after is not None else None,
    })


def _settlement_report(
    actor: _Rows, actor_id: int, report: JsonObject, demands: Mapping[str, int],
    basket: Mapping[str, int] | None, totals: _SettlementTotals,
) -> None:
    """Record the Rust satisfaction ratio and reset-basket score, then aggregate market and production totals."""
    consumed = report["population_consumed"]
    score = _fulfillment(basket, consumed) if basket is not None else None
    if score is not None:
        totals.fixed_fulfillment[actor_id] = score
    fulfillment = report["satisfaction_percent"] if any(qty > 0 for qty in demands.values()) else None
    if fulfillment is not None:
        totals.current_fulfillment.append(fulfillment)
    actor.scalars({
        "fulfillment": fulfillment,
        "fixed_basket_fulfillment": score,
        "market_trades": report["market_trades"],
    })
    for metric in ("produced", "population_consumed", "project_consumed", "production_consumed",
                   "production_tax", "market_trade_units", "trade_received"):
        actor.materials(metric, report[metric])
    totals.production.update(report["produced"])
    totals.trade.update(report["market_trade_units"])
    totals.trade_count += report["market_trades"]


def _nation_taxes(closing: TurnState) -> dict[int, Counter[str]]:
    """Attribute production taxes to each settlement's reported source nation for the closing turn."""
    tax_paid: dict[int, Counter[str]] = defaultdict(Counter)
    for observation in closing.nation_observations.values():
        report = observation["last_turn"]
        if report is None:
            raise ValueError(f'nation {observation["nation_id"]} has no report for closing turn {closing.turn}')
        for settlement_tax in report["taxes"]["settlements"].values():
            tax_paid[settlement_tax["nation_id"]].update(settlement_tax["production_tax"])
    return tax_paid


def _subsidies(actor: _Rows, actions: Sequence[ActionResult], *, present: bool) -> None:
    """Sum the gold and materials delivered by applied subsidy commands."""
    effects = [
        action["outcome"]["effect"] for action in actions
        if action["outcome"]["status"] == "applied"
        and action["outcome"]["effect"]["effect"] == "subsidy_delivered"
    ]
    delivered: Counter[str] = Counter()
    for effect in effects:
        delivered.update(effect["delivered"])
    actor.add("subsidy_gold", sum(effect["gold"] for effect in effects))
    actor.materials("subsidy_material", delivered, known=present)


def _nation_finances(actor: _Rows, after: NationObservation | None, materials: set[str]) -> None:
    """Report stock, upkeep paid and tax stock flows, marking extinct nations' balances as missing."""
    if after is None:
        actor.scalars({"decree_upkeep_gold": None, "army_upkeep_gold": None, "army_upkeep_food": None})
        actor.materials("stock", dict.fromkeys(materials), known=False)
        return
    stock = after["stock"]
    materials.update(stock)
    actor.materials("stock", {material: stock.get(material, 0) for material in materials})
    report = after["last_turn"]
    upkeep = report["military"]["upkeep"]
    actor.scalars({
        "decree_upkeep_gold": report["decree_upkeep"]["gold_paid"],
        "army_upkeep_gold": upkeep["gold_paid"],
        "army_upkeep_food": upkeep["food_paid"],
    })
    actor.materials("army_upkeep_food_by_material", upkeep.get("food_paid_by_material", {}))
    actor.materials("tax_stock_received", report["taxes"]["stock_received"])
    actor.materials("tax_stock_lost", report["taxes"]["stock_lost"])


def _scenario_metrics(
    rows: _Rows, opening: TurnState, closing: TurnState, lifecycle: Lifecycle,
    totals: _SettlementTotals, initial_baskets: Mapping[int, Mapping[str, int]],
) -> None:
    """Aggregate market trades and fulfillment, scoring vanished settlements zero in the fixed reset cohort."""
    fixed_fulfillment = totals.fixed_fulfillment
    current_fulfillment = totals.current_fulfillment
    rows.scalars({
        "settlements": len(closing.settlement_observations),
        "population": sum(item["population"] for item in closing.settlement_observations.values()),
        "nations_opening": len(opening.nation_observations),
        "nations_closing": len(closing.nation_observations),
        "owner_changes": len(lifecycle["owner_changes"]),
        "extinct_nations": len(set(lifecycle["extinct_nation_ids"])),
        "market_trades": totals.trade_count,
        "fixed_basket_fulfillment": (
            mean(fixed_fulfillment.get(actor_id, 0.0) for actor_id in initial_baskets)
            if initial_baskets else None
        ),
        "fixed_basket_size": len(initial_baskets),
        "live_fixed_basket_fulfillment": mean(fixed_fulfillment.values()) if fixed_fulfillment else None,
        "live_fixed_basket_size": len(fixed_fulfillment),
        "live_fulfillment": mean(current_fulfillment) if current_fulfillment else None,
        "live_fulfillment_size": len(current_fulfillment),
    })
    rows.materials("produced", totals.production)
    rows.materials("market_trade_units", totals.trade)


def _operations_metrics(rows: _Rows, intent: TurnIntent) -> None:
    """Report choice counts, nearest-rank p50 and p95 decision latencies, token totals and full turn duration."""
    statuses = Counter(choice.status for choice in intent.choices)
    for status in _CHOICE_STATUSES:
        rows.add("choice:" + status, statuses[status])
    elapsed = [choice.elapsed_s for choice in intent.choices if choice.elapsed_s is not None]
    input_tokens = [choice.input_tokens for choice in intent.choices if choice.input_tokens is not None]
    output_tokens = [choice.output_tokens for choice in intent.choices if choice.output_tokens is not None]
    rows.scalars({
        "decision_seconds_p50": _percentile(elapsed, 0.50),
        "decision_seconds_p95": _percentile(elapsed, 0.95),
        "decision_timing_count": len(elapsed),
        "input_tokens": sum(input_tokens) if input_tokens else None,
        "output_tokens": sum(output_tokens) if output_tokens else None,
        "turn_seconds": intent.elapsed_s,
        "actor_queue_seconds": sum(choice.queue_s for choice in intent.choices),
    })
    providers = [choice for choice in intent.choices if choice.api_calls is not None]
    if providers:
        calls = [call for choice in providers for call in choice.calls]
        cached = [call.cached_tokens for call in calls if call.cached_tokens is not None]
        rows.scalars({
            "api_calls": sum(choice.api_calls for choice in providers),
            "questions": sum(call.questions for call in calls),
            "context_bytes": sum(call.context_bytes for call in calls),
            "request_bytes": sum(call.request_bytes for call in calls),
            "unknown_input_calls": sum(call.input_tokens is None for call in calls),
            "unknown_output_calls": sum(call.output_tokens is None for call in calls),
            "cached_tokens": sum(cached) if cached else None,
            "catalog_hits": sum(choice.catalog_hit is True for choice in providers),
            "catalog_lookups": sum(choice.catalog_hit is not None for choice in providers),
            "http_queue_seconds": sum(call.queue_s for call in calls),
            "encode_seconds": sum(call.encode_s for call in calls),
            "transport_seconds": sum(call.transport_s for call in calls if call.transport_s is not None),
            "decode_seconds": sum(call.decode_s for call in calls if call.decode_s is not None),
        })


class TurnEvaluator:
    """One evaluator per episode. It can be reused after a reset at turn 0."""

    def __init__(self) -> None:
        """Initialize the episode's reset baskets, observation history and turn counter."""
        self._initial_baskets: dict[int, dict[str, int]] = {}
        self._settlements: dict[int, SettlementObservation] = {}
        self._nation_materials: dict[int, set[str]] = {}
        self._next_turn = 0

    def evaluate(self, intent: TurnIntent, result: TurnResponse) -> Sequence[JsonObject]:
        """Emit deterministic closing metrics for both roles, the scenario and run operations."""
        opening, closing = intent.opening, result.state
        if closing.turn != opening.turn + 1 or (opening.turn != 0 and opening.turn != self._next_turn):
            raise ValueError("the evaluator requires consecutive completed turns starting at reset")
        if opening.turn == 0:
            self._reset(opening)

        rows: list[MetricRow] = []
        choices = {(choice.role, choice.entity_id): choice for choice in intent.choices}
        nation_actions = {item.nation_id: item.results for item in result.nation_decisions}
        settlement_actions = {item.settlement_id: item.results for item in result.settlement_decisions}
        totals = self._evaluate_settlements(rows, opening, closing, choices, settlement_actions)
        self._evaluate_nations(rows, result, choices, nation_actions, totals.associated_commands)
        scenario = _Rows(rows, closing.turn, "scenario")
        _scenario_metrics(scenario, opening, closing, result.lifecycle, totals, self._initial_baskets)
        _commands(scenario, [action for actions in (*nation_actions.values(), *settlement_actions.values())
                             for action in actions])
        _operations_metrics(_Rows(rows, closing.turn, "operations"), intent)
        self._next_turn = closing.turn
        return [dict(row) for row in rows]

    def _reset(self, opening: TurnState) -> None:
        """Snapshot positive-demand baskets and initial inventory history from the episode's opening state."""
        self._initial_baskets = {
            actor_id: dict(observation["needs_per_turn"])
            for actor_id, observation in opening.settlement_observations.items()
            if any(amount > 0 for amount in observation["needs_per_turn"].values())
        }
        self._settlements = dict(opening.settlement_observations)
        self._nation_materials = {
            actor_id: set(observation["stock"])
            for actor_id, observation in opening.nation_observations.items()
        }

    def _evaluate_settlements(
        self, rows: list[MetricRow], opening: TurnState, closing: TurnState, choices: _Choices, by_actor: _Actions,
    ) -> _SettlementTotals:
        """Emit settlement metrics in ID order and aggregate their activity using opening command ownership."""
        totals = _SettlementTotals()
        settlement_ids = self._settlements.keys() | closing.settlement_observations.keys()
        for actor_id in sorted(settlement_ids):
            before = opening.settlement_observations.get(actor_id)
            after = closing.settlement_observations.get(actor_id)
            actor = _Rows(rows, closing.turn, "settlement", actor_id)
            actions = by_actor.get(actor_id, ())
            opening_owner = before["nation"]["nation_id"] if before is not None else None
            if opening_owner is not None:
                totals.associated_commands.setdefault(opening_owner, []).extend(actions)
            _commands(actor, actions)
            _choice_status(actor, choices.get(("settlement", actor_id)))
            _settlement_state(actor, before, after)
            self._evaluate_settlement_inventory(actor, actor_id, before, after, totals)
        self._settlements.update(closing.settlement_observations)
        return totals

    def _evaluate_settlement_inventory(
        self, actor: _Rows, actor_id: int, before: SettlementObservation | None, after: SettlementObservation | None,
        totals: _SettlementTotals,
    ) -> None:
        """Track stock and report closing activity, preserving unknown values for vanished settlements."""
        if after is None:
            actor.scalars({"fulfillment": None, "fixed_basket_fulfillment": None, "market_trades": None})
            actor.materials(
                "stock", dict.fromkeys(self._settlements[actor_id]["inventory"]["stored"]), known=False,
            )
            return

        prior = self._settlements.get(actor_id)
        stock = after["inventory"]["stored"]
        stock_materials = stock.keys() | (prior["inventory"]["stored"].keys() if prior else set())
        actor.materials("stock", {material: stock.get(material, 0) for material in stock_materials})
        report = after["last_turn"]
        if report is None:
            raise ValueError(f"settlement {actor_id} has no report for closing turn {actor.turn}")
        demands = (before if before is not None else after)["needs_per_turn"]
        _settlement_report(actor, actor_id, report, demands, self._initial_baskets.get(actor_id), totals)

    def _evaluate_nations(
        self, rows: list[MetricRow], result: TurnResponse, choices: _Choices,
        by_actor: _Actions, associated_commands: _Actions,
    ) -> None:
        """Emit national command, subsidy, lifecycle and economic metrics in actor ID order."""
        closing = result.state
        changes = result.lifecycle["owner_changes"]
        extinct = set(result.lifecycle["extinct_nation_ids"])
        gained = Counter(change["to_nation_id"] for change in changes)
        lost = Counter(change["from_nation_id"] for change in changes)
        nation_ids = self._nation_materials.keys() | closing.nation_observations.keys()
        tax_paid = _nation_taxes(closing)
        for actor_id in sorted(nation_ids):
            after = closing.nation_observations.get(actor_id)
            actor = _Rows(rows, closing.turn, "nation", actor_id)
            actions = by_actor.get(actor_id, ())
            _commands(actor, actions)
            _commands(actor, associated_commands.get(actor_id, ()), "opening_settlement_")
            _choice_status(actor, choices.get(("nation", actor_id)))
            _subsidies(actor, actions, present=after is not None)
            actor.materials("production_tax", tax_paid[actor_id], known=after is not None)
            actor.scalars({
                "present": int(after is not None),
                "extinct": int(actor_id in extinct),
                "settlements_gained": gained[actor_id],
                "settlements_lost": lost[actor_id],
                "treasury": after["treasury"] if after is not None else None,
                "settlements": len(after["settlements"]) if after is not None else None,
                "population": sum(item["population"] for item in after["settlements"]) if after is not None else None,
            })
            _nation_finances(actor, after, self._nation_materials.setdefault(actor_id, set()))
