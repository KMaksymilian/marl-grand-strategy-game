"""Cooperative reward and diagnostics for the settlement turn contract."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import mean
from typing import Any


Observation = Mapping[str, Any]
Observations = Mapping[int, Observation]


@dataclass(frozen=True)
class SettlementMetrics:
    opening_population: int
    closing_population: int
    demand: Mapping[str, int]
    consumed: Mapping[str, int]
    fulfillment: float
    fixed_basket_fulfillment: float
    shortage: bool
    produced: Mapping[str, int]
    lost: Mapping[str, int]
    trade_received: Mapping[str, int]
    market_trade_count: int
    market_trade_units: Mapping[str, int]
    happiness: float | None


@dataclass(frozen=True)
class TurnMetrics:
    reward: float
    settlements: Mapping[int, SettlementMetrics]
    submitted_actions: int
    rejected_actions: int

    @property
    def rejection_rate(self) -> float | None:
        if self.submitted_actions == 0:
            return None
        return self.rejected_actions / self.submitted_actions


def _fulfillment(demand: Mapping[str, int], consumed: Mapping[str, int]) -> float:
    ratios = [
        min(consumed.get(product, 0), quantity) / quantity
        for product, quantity in demand.items()
        if quantity > 0
    ]
    return mean(ratios) if ratios else 0.0


def summarize_turn(
    initial: Observations,
    before: Observations,
    after: Observations,
    outcomes: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
) -> TurnMetrics:
    """Measure a completed step from its initial, opening and closing observations."""
    if not initial or initial.keys() != before.keys() or initial.keys() != after.keys():
        raise ValueError("metrics require a nonempty, fixed settlement cohort")

    settlements = {}
    for settlement_id in initial:
        opening = before[settlement_id]
        closing = after[settlement_id]
        report = closing["last_turn"]
        if report is None or closing["turn"] != opening["turn"] + 1:
            raise ValueError("metrics require an observation pair spanning one completed turn")

        demand = dict(opening["needs_per_turn"])
        consumed = dict(report["population_consumed"])
        settlements[settlement_id] = SettlementMetrics(
            opening_population=opening["population"],
            closing_population=closing["population"],
            demand=demand,
            consumed=consumed,
            fulfillment=_fulfillment(demand, consumed),
            fixed_basket_fulfillment=_fulfillment(
                initial[settlement_id]["needs_per_turn"], consumed
            ),
            shortage=bool(report["missing_needs"]),
            produced=dict(report["produced"]),
            lost=dict(report["lost"]),
            trade_received=dict(report["trade_received"]),
            market_trade_count=report["market_trades"],
            market_trade_units=dict(report["market_trade_units"]),
            happiness=closing.get("happiness"),
        )

    attempted = rejected = 0
    for results in (outcomes or {}).values():
        for result in results:
            attempted += 1
            rejected += result["outcome"]["status"] == "rejected"

    return TurnMetrics(
        reward=mean(metrics.fulfillment for metrics in settlements.values()),
        settlements=settlements,
        submitted_actions=attempted,
        rejected_actions=rejected,
    )


def shrinking_basket_warnings(
    previous: TurnMetrics, current: TurnMetrics
) -> tuple[int, ...]:
    """Identify local score gains accompanied by a shrinking opening needs basket."""
    warnings = []
    for settlement_id, now in current.settlements.items():
        old = previous.settlements[settlement_id]
        if (
            now.opening_population < old.opening_population
            and any(
                now.demand.get(product, 0) < quantity
                for product, quantity in old.demand.items()
            )
            and now.fulfillment > old.fulfillment
            and now.fixed_basket_fulfillment <= old.fixed_basket_fulfillment
        ):
            warnings.append(settlement_id)
    return tuple(sorted(warnings))
