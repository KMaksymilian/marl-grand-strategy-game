"""Actor-local rewards computed once per resolved turn, before learner scaling."""

from dataclasses import dataclass
from math import isfinite
from typing import Protocol

from ml_brain.contracts import ActionResult, Role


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


class PopulationReward:
    """Settlement utility difference. Absence at termination indicates elimination."""

    version = "population-delta/v1"

    @staticmethod
    def utility(population: int, initial: int) -> float:
        return min(population / (1.5 * initial), 1.0) if initial > 0 else 0.0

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
