"""Actor-local rewards computed once per resolved turn, before learner scaling."""

from dataclasses import dataclass
from math import isfinite
from typing import Protocol

from ml_brain.connection.contracts import ActionResult, Role

POPULATION_CAP = 1_500
GOLD_HALF_SATURATION = 1_000
POPULATION_WEIGHT = 0.50
HAPPINESS_WEIGHT = 0.30
GOLD_WEIGHT = 0.20


@dataclass(frozen=True)
class RewardContext:
    role: Role
    actor_id: int
    initial: dict | None
    before: dict | None
    after: dict | None
    results: tuple[ActionResult, ...]
    terminated: bool
    owner_changed: bool


@dataclass(frozen=True)
class Reward:
    value: float
    components: tuple[tuple[str, float], ...]
    version: str

    def __post_init__(self):
        if not isfinite(self.value) or any(not isfinite(v) for _, v in self.components):
            raise ValueError("Non-finite reward")


class RewardFunction(Protocol):
    def __call__(self, context: RewardContext) -> Reward: ...


class ZeroReward:
    def __call__(self, context: RewardContext) -> Reward:
        return Reward(0.0, (), "zero/v1")


def _population(observation: dict | None) -> int | None:
    value = observation.get("population") if observation is not None else None
    return value if type(value) is int and value >= 0 else None


def _population_score(population: int) -> float:
    return min(population, POPULATION_CAP) / POPULATION_CAP


class PopulationReward:
    """Settlement utility difference. Absence at termination indicates elimination."""

    version = f"population-delta/v2(cap={POPULATION_CAP})"

    @staticmethod
    def utility(population: int, initial: int) -> float:
        return _population_score(population) if initial > 0 else 0.0

    def __call__(self, context: RewardContext) -> Reward:
        initial = _population(context.initial)
        before = _population(context.before)
        after = _population(context.after)
        if context.terminated and context.after is None:
            after = 0
        if context.role != "settlement" or not initial or before is None or after is None:
            return Reward(0.0, (("unavailable", 1.0),), self.version)
        start = self.utility(before, initial)
        end = self.utility(after, initial)
        return Reward(end - start, (("utility_before", start), ("utility_after", end)), self.version)


def _utilities(observation: dict) -> dict[str, float]:
    scores = {}
    population = _population(observation)
    if population is not None:
        scores["population"] = _population_score(population)
    happiness = observation.get("happiness")
    if type(happiness) in (float, int) and 0 <= happiness <= 100:
        scores["happiness"] = happiness / 100
    gold = observation.get("gold")
    if type(gold) is int and gold >= 0:
        scores["gold"] = gold / (gold + GOLD_HALF_SATURATION)
    return scores


class SettlementReward:
    """Weighted changes over comparable actor-local signals, with no learner scaling."""

    weights = (("population", POPULATION_WEIGHT), ("happiness", HAPPINESS_WEIGHT),
               ("gold", GOLD_WEIGHT))
    version = (f"settlement-delta/v1(cap={POPULATION_CAP},gold_half={GOLD_HALF_SATURATION},"
               f"weights={weights})")

    def __call__(self, context: RewardContext) -> Reward:
        if context.role != "settlement" or context.before is None:
            return Reward(0.0, (("unavailable", 1.0),), self.version)
        before = _utilities(context.before)
        after = _utilities(context.after or {})
        if context.terminated and context.after is None:
            after = dict.fromkeys(before, 0.0)
        components = []
        total = 0.0
        for name, weight in self.weights:
            if name not in before or name not in after:
                components.append((f"{name}.unavailable", 1.0))
                continue
            contribution = weight * (after[name] - before[name])
            total += contribution
            components.extend(((f"{name}.before", before[name]), (f"{name}.after", after[name]),
                               (f"{name}.reward", contribution)))
        return Reward(total, tuple(components), self.version)


@dataclass(frozen=True)
class HybridReward:
    """The caller supplies a team signal without exposing teammates' observations."""

    individual: RewardFunction
    team: RewardFunction
    team_weight: float

    def __post_init__(self):
        if not 0 <= self.team_weight <= 1:
            raise ValueError("team_weight must be in [0, 1]")

    def __call__(self, context: RewardContext) -> Reward:
        local = self.individual(context)
        team = self.team(context)
        weight = self.team_weight
        components = (
            ("individual", local.value),
            ("team", team.value),
            *((f"individual.{k}", v) for k, v in local.components),
            *((f"team.{k}", v) for k, v in team.components),
        )
        return Reward(
            (1 - weight) * local.value + weight * team.value,
            components,
            f"hybrid/v1({local.version},{team.version},{float(weight)!r})",
        )
