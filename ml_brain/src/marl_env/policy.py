"""The interface between an observation and a settlement's next commands."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from .environment import Action, Observation


ActionsBySettlement = Mapping[int, Sequence[Action]]
ChooseActions = Callable[[Observation], Sequence[Action]]
ChooseBatch = Callable[[Mapping[int, Observation]], ActionsBySettlement]


class SettlementPolicy(Protocol):
    def actions(self, observation: Observation) -> Sequence[Action]: ...


@dataclass(frozen=True)
class LocalPolicy:
    actions: ChooseActions


@dataclass(frozen=True)
class BatchPolicy:
    """Adapt an existing batch callback to the policy interface."""

    actions_batch: ChooseBatch

    def actions(self, observation: Observation) -> Sequence[Action]:
        settlement = observation["settlement_id"]
        return self.actions_batch({settlement: observation})[settlement]


def choose_actions(
    policy: SettlementPolicy, observations: Mapping[int, Observation],
) -> ActionsBySettlement:
    batch = getattr(policy, "actions_batch", None)
    if callable(batch):
        return batch(observations)
    return {settlement: policy.actions(observation) for settlement, observation in observations.items()}
