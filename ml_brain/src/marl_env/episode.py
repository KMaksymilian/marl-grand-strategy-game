"""Run one Rust episode and collect policy-independent results."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from statistics import mean
from time import perf_counter

from .environment import SettlementEnvironment, TurnResult
from .metrics import TurnMetrics, shrinking_basket_warnings, summarize_turn
from .policy import ActionsBySettlement, SettlementPolicy, choose_actions


@dataclass(frozen=True)
class EpisodeTurn:
    result: TurnResult
    metrics: TurnMetrics
    actions: ActionsBySettlement
    warnings: tuple[int, ...]
    inference_seconds: float | None = None
    usage: tuple[dict, ...] = ()

    @property
    def fixed_basket_fulfillment(self) -> float:
        return mean(row.fixed_basket_fulfillment for row in self.metrics.settlements.values())

    @property
    def population(self) -> dict[int, int]:
        return {key: value["population"] for key, value in self.result.observations.items()}

    def metrics_sha256(self) -> str:
        payload = json.dumps(asdict(self.metrics), sort_keys=True, allow_nan=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def decision(self) -> dict:
        return {
            "turn": self.result.turn, "actions": self.actions, "outcomes": self.result.outcomes,
            "metrics_sha256": self.metrics_sha256(),
            "policy_usage": self.usage, "policy_inference_seconds": self.inference_seconds,
        }

    def policy_metrics(self) -> dict[str, int | float]:
        metrics = {}
        if self.inference_seconds is not None:
            metrics["policy_inference_seconds"] = self.inference_seconds
        if self.usage:
            metrics.update({
                "policy_calls": sum(bool(item.get("request_made", True)) for item in self.usage),
                "policy_api_errors": sum(item["status"] == "api_error" for item in self.usage),
                "policy_invalid_responses": sum(item["status"] == "invalid_response" for item in self.usage),
                "policy_budget_exhausted": sum(item["status"] == "budget_exhausted" for item in self.usage),
            })
            for name in ("latency_seconds", "input_tokens", "output_tokens", "cost"):
                values = [item[name] for item in self.usage if item.get(name) is not None]
                if values:
                    metrics[f"policy_{name}"] = sum(values)
        return metrics


class Episode:
    def __init__(self, environment: SettlementEnvironment, seed: int | None = None):
        self.environment = environment
        self.initial = self.observations = environment.reset(seed)
        self.turns = 0
        self._previous_metrics: TurnMetrics | None = None
        self._reward = self._fixed_basket = 0.0
        self._shortages = self._warnings = 0
        self._trade_units = Counter()
        self._received = Counter()
        self._rejections = Counter()
        self._policy_metrics = Counter()

    def step(
        self, actions: ActionsBySettlement, *, inference_seconds: float | None = None,
        usage: tuple[dict, ...] = (),
    ) -> EpisodeTurn:
        result = self.environment.step(actions)
        metrics = summarize_turn(self.initial, self.observations, result.observations, result.outcomes)
        warnings = () if self._previous_metrics is None else shrinking_basket_warnings(
            self._previous_metrics, metrics,
        )
        turn = EpisodeTurn(result, metrics, actions, warnings, inference_seconds, usage)
        self.turns += 1
        self._reward += metrics.reward
        self._fixed_basket += turn.fixed_basket_fulfillment
        self._warnings += len(warnings)
        for row in metrics.settlements.values():
            self._shortages += row.shortage
            self._trade_units.update(row.market_trade_units)
            self._received.update(row.trade_received)
        for outcomes in result.outcomes.values():
            for item in outcomes:
                outcome = item["outcome"]
                if outcome["status"] == "rejected":
                    self._rejections[outcome["error"]["reason"]] += 1
        self._policy_metrics.update(turn.policy_metrics())
        self.observations = result.observations
        self._previous_metrics = metrics
        return turn

    def play(self, policy: SettlementPolicy, horizon: int | None = None) -> Iterator[EpisodeTurn]:
        drain = getattr(policy, "drain_usage", None)
        while not self.environment.episode_ended and (horizon is None or self.turns < horizon):
            start = perf_counter()
            actions = choose_actions(policy, self.observations)
            elapsed = perf_counter() - start
            usage = tuple(drain()) if callable(drain) else ()
            yield self.step(actions, inference_seconds=elapsed, usage=usage)

    def summary(self) -> dict:
        attempted = self.environment.attempted_actions
        rejected = self.environment.rejected_actions
        return {
            "turns": self.turns,
            "settlements": list(self.environment.agent_ids),
            "mean_reward": self._reward / self.turns if self.turns else None,
            "mean_fixed_basket_fulfillment": self._fixed_basket / self.turns if self.turns else None,
            "settlement_turns_with_shortages": self._shortages,
            "shrinking_basket_warnings": self._warnings,
            "market_trade_units_by_material": dict(self._trade_units),
            "trade_received_units_including_unsold_stock": dict(self._received),
            "initial_population": {key: value["population"] for key, value in self.initial.items()},
            "final_population": {key: value["population"] for key, value in self.observations.items()},
            "attempted_actions": attempted,
            "rejected_actions": rejected,
            "rejection_rate": rejected / attempted if attempted else None,
            "rejection_reasons": dict(self._rejections),
            **self._policy_metrics,
        }
