"""Deterministic closing-turn metrics for the dual-role bridge.

Material quantities are Rust internal units. Fixed-basket fulfillment averages
the capped consumed/demand ratio of each material with positive demand at reset.
Resource maps are sparse. A material_series:<metric> scalar marks quantities
whose omitted material keys are zero. Explicitly missing values use JSON null
and an empty CSV cell.
Trade executions count at the host market. Returned cargo and released
reservations stay in the separately reported Rust trade_received quantity.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from statistics import mean
from typing import Literal, TypedDict

from ..contracts import ActionResult, JsonObject, SettlementObservation, TurnResponse
from ..orchestrator import TurnIntent

METRIC_VERSION = 1
METRIC_COLUMNS = ("turn", "scope", "actor_id", "metric", "material", "value")
MATERIAL_SERIES_PREFIX = "material_series:"
Scope = Literal["nation", "settlement", "scenario", "operations"]
MetricValue = int | float | None
_CHOICE_STATUSES = ("unassigned", "abstain", "submitted", "timeout", "backend_error", "invalid_output")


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
        self.sink.append(MetricRow(
            turn=self.turn, scope=self.scope, actor_id=self.actor_id,
            metric=metric, material=material, value=value,
        ))

    def scalars(self, entries: Mapping[str, MetricValue]) -> None:
        for metric, value in entries.items():
            self.add(metric, value)

    def materials(self, metric: str, values: Mapping[str, MetricValue], *, known: bool = True) -> None:
        if known:
            self.add(MATERIAL_SERIES_PREFIX + metric, 1)
        for material, value in sorted(values.items()):
            self.add(metric, value, material)


def _commands(rows: _Rows, actions: Sequence[ActionResult], prefix: str = "") -> None:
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
    return sorted(samples)[ceil(len(samples) * percentile) - 1] if samples else None


def _fulfillment(demand: Mapping[str, int], consumed: Mapping[str, int]) -> float:
    ratios = [
        min(consumed.get(product, 0), quantity) / quantity
        for product, quantity in demand.items()
        if quantity > 0
    ]
    return mean(ratios) if ratios else 0.0


class TurnEvaluator:
    """One evaluator per episode. It can be reused after a reset at turn 0."""

    def __init__(self) -> None:
        self._initial_baskets: dict[int, dict[str, int]] = {}
        self._settlements: dict[int, SettlementObservation] = {}
        self._nation_materials: dict[int, set[str]] = {}
        self._next_turn = 0

    def evaluate(self, intent: TurnIntent, result: TurnResponse) -> Sequence[JsonObject]:
        opening, closing = intent.opening, result.state
        if closing.turn != opening.turn + 1 or (opening.turn != 0 and opening.turn != self._next_turn):
            raise ValueError("the evaluator requires consecutive completed turns starting at reset")
        if opening.turn == 0:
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

        rows: list[MetricRow] = []
        turn = closing.turn
        scenario = _Rows(rows, turn, "scenario")
        operations = _Rows(rows, turn, "operations")
        choices = {(choice.role, choice.entity_id): choice for choice in intent.choices}
        nation_actions = {item.nation_id: item.results for item in result.nation_decisions}
        settlement_actions = {item.settlement_id: item.results for item in result.settlement_decisions}
        changes = result.lifecycle["owner_changes"]
        extinct = set(result.lifecycle["extinct_nation_ids"])
        gained = Counter(change["to_nation_id"] for change in changes)
        lost = Counter(change["from_nation_id"] for change in changes)

        production: Counter[str] = Counter()
        trade: Counter[str] = Counter()
        trade_count = 0
        current_fulfillment = []
        fixed_fulfillment = {}
        associated_commands: dict[int, list[ActionResult]] = defaultdict(list)

        settlement_ids = self._settlements.keys() | closing.settlement_observations.keys()
        for actor_id in sorted(settlement_ids):
            before = opening.settlement_observations.get(actor_id)
            after = closing.settlement_observations.get(actor_id)
            actor = _Rows(rows, turn, "settlement", actor_id)
            actions = settlement_actions.get(actor_id, ())
            opening_owner = before["nation"]["nation_id"] if before is not None else None
            if opening_owner is not None:
                associated_commands[opening_owner].extend(actions)
            _commands(actor, actions)

            choice = choices.get(("settlement", actor_id))
            for status in _CHOICE_STATUSES:
                actor.add("choice:" + status, int(choice is not None and choice.status == status))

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
            if after is None:
                actor.scalars({"fulfillment": None, "fixed_basket_fulfillment": None, "market_trades": None})
                actor.materials(
                    "stock", dict.fromkeys(self._settlements[actor_id]["inventory"]["stored"]), known=False,
                )
                continue

            prior = self._settlements.get(actor_id)
            stock = after["inventory"]["stored"]
            stock_materials = stock.keys() | (prior["inventory"]["stored"].keys() if prior else set())
            actor.materials("stock", {material: stock.get(material, 0) for material in stock_materials})
            report = after["last_turn"]
            if report is None:
                raise ValueError(f"settlement {actor_id} has no report for closing turn {turn}")
            consumed = report["population_consumed"]
            # The Rust ratio describes demand for this turn. Fixed-basket scoring
            # holds the original need quantities constant across population changes.
            basket = self._initial_baskets.get(actor_id)
            score = _fulfillment(basket, consumed) if basket is not None else None
            if score is not None:
                fixed_fulfillment[actor_id] = score
            demands = (before if before is not None else after)["needs_per_turn"]
            fulfillment = report["satisfaction_percent"] if any(qty > 0 for qty in demands.values()) else None
            if fulfillment is not None:
                current_fulfillment.append(fulfillment)
            actor.scalars({
                "fulfillment": fulfillment,
                "fixed_basket_fulfillment": score,
                "market_trades": report["market_trades"],
            })
            for metric in ("produced", "population_consumed", "project_consumed", "production_consumed",
                           "production_tax", "market_trade_units", "trade_received"):
                actor.materials(metric, report[metric])
            production.update(report["produced"])
            trade.update(report["market_trade_units"])
            trade_count += report["market_trades"]

        self._settlements.update(closing.settlement_observations)

        nation_ids = self._nation_materials.keys() | closing.nation_observations.keys()
        tax_paid: dict[int, Counter[str]] = defaultdict(Counter)
        for observation in closing.nation_observations.values():
            report = observation["last_turn"]
            if report is None:
                raise ValueError(f'nation {observation["nation_id"]} has no report for closing turn {turn}')
            for settlement_tax in report["taxes"]["settlements"].values():
                tax_paid[settlement_tax["nation_id"]].update(settlement_tax["production_tax"])

        for actor_id in sorted(nation_ids):
            after = closing.nation_observations.get(actor_id)
            actor = _Rows(rows, turn, "nation", actor_id)
            actions = nation_actions.get(actor_id, ())
            _commands(actor, actions)
            _commands(actor, associated_commands.get(actor_id, ()), "opening_settlement_")
            choice = choices.get(("nation", actor_id))
            for status in _CHOICE_STATUSES:
                actor.add("choice:" + status, int(choice is not None and choice.status == status))

            effects = [
                action["outcome"]["effect"] for action in actions
                if action["outcome"]["status"] == "applied"
                and action["outcome"]["effect"]["effect"] == "subsidy_delivered"
            ]
            delivered: Counter[str] = Counter()
            for effect in effects:
                delivered.update(effect["delivered"])
            actor.add("subsidy_gold", sum(effect["gold"] for effect in effects))
            actor.materials("subsidy_material", delivered, known=after is not None)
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
            materials = self._nation_materials.setdefault(actor_id, set())
            if after is None:
                actor.scalars({"decree_upkeep_gold": None, "army_upkeep_gold": None, "army_upkeep_food": None})
                actor.materials("stock", dict.fromkeys(materials), known=False)
                continue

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

        scenario.scalars({
            "settlements": len(closing.settlement_observations),
            "population": sum(item["population"] for item in closing.settlement_observations.values()),
            "nations_opening": len(opening.nation_observations),
            "nations_closing": len(closing.nation_observations),
            "owner_changes": len(changes),
            "extinct_nations": len(extinct),
            "market_trades": trade_count,
            "fixed_basket_fulfillment": (
                mean(fixed_fulfillment.get(actor_id, 0.0) for actor_id in self._initial_baskets)
                if self._initial_baskets else None
            ),
            "fixed_basket_size": len(self._initial_baskets),
            "live_fixed_basket_fulfillment": mean(fixed_fulfillment.values()) if fixed_fulfillment else None,
            "live_fixed_basket_size": len(fixed_fulfillment),
            "live_fulfillment": mean(current_fulfillment) if current_fulfillment else None,
            "live_fulfillment_size": len(current_fulfillment),
        })
        scenario.materials("produced", production)
        scenario.materials("market_trade_units", trade)
        _commands(scenario, [action for actions in (*nation_actions.values(), *settlement_actions.values())
                             for action in actions])

        statuses = Counter(choice.status for choice in intent.choices)
        for status in _CHOICE_STATUSES:
            operations.add("choice:" + status, statuses[status])
        elapsed = [choice.elapsed_s for choice in intent.choices if choice.elapsed_s is not None]
        input_tokens = [choice.input_tokens for choice in intent.choices if choice.input_tokens is not None]
        output_tokens = [choice.output_tokens for choice in intent.choices if choice.output_tokens is not None]
        operations.scalars({
            "decision_seconds_p50": _percentile(elapsed, 0.50),
            "decision_seconds_p95": _percentile(elapsed, 0.95),
            "decision_timing_count": len(elapsed),
            "input_tokens": sum(input_tokens) if input_tokens else None,
            "output_tokens": sum(output_tokens) if output_tokens else None,
            "turn_seconds": intent.elapsed_s,
        })
        self._next_turn = turn
        return [dict(row) for row in rows]
