"""Deterministic references for the two v2 agent roles."""

from ..policies import ShortageAwarePolicy
from .contracts import (
    DecisionContext, NationChoice, NationObservation, SettlementChoice, SettlementObservation,
)

_TARGET_SETTLEMENT_GOLD = 3


class ReferenceNationAgent:
    """Top up the poorest owned settlement, breaking ties by settlement ID."""

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice:
        if "subsidize" not in context.allowed_action_types:
            return {"kind": "abstain"}

        poorest = min(
            observation["settlements"],
            key=lambda settlement: (settlement["gold"], settlement["settlement_id"]),
            default=None,
        )
        if poorest is None:
            return {"kind": "abstain"}
        grant = _TARGET_SETTLEMENT_GOLD - poorest["gold"]
        if not 0 < grant <= observation["treasury"]:
            return {"kind": "abstain"}

        return {"kind": "actions", "actions": [{
            "type": "subsidize", "settlement_id": poorest["settlement_id"],
            "gold": grant, "resources": {},
        }]}


class ReferenceSettlementAgent:
    """Adapt the existing ShortageAwarePolicy to a role-specific choice."""

    def __init__(self) -> None:
        self._policy = ShortageAwarePolicy()

    def decide(
        self, observation: SettlementObservation, context: DecisionContext,
    ) -> SettlementChoice:
        actions = [
            action for action in self._policy.actions(observation)
            if action["type"] in context.allowed_action_types
        ]
        if not actions:
            return {"kind": "abstain"}
        return {"kind": "actions", "actions": actions}
