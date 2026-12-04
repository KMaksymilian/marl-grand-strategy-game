"""Verify role-local reference policies."""

from copy import deepcopy
import unittest

from ml_brain import DecisionContext
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent


NATION_CONTEXT = DecisionContext(0, 7, "nation", ("subsidize",), 2026, 0)
SETTLEMENT_CONTEXT = DecisionContext(0, 4, "settlement", ("publish_market_offers",), 2026, 0)


class ReferenceAgentTest(unittest.TestCase):
    def test_subsidy_uses_observed_balance_and_breaks_ties_by_id(self):
        """Verify that the nation policy uses observed gold balances and breaks ties by settlement ID."""
        observation = {"treasury": 2, "settlements": [
            {"settlement_id": 9, "gold": 1},
            {"settlement_id": 2, "gold": 3},
            {"settlement_id": 4, "gold": 1},
        ]}
        original = deepcopy(observation)
        agent = ReferenceNationAgent()
        expected = {"kind": "actions", "actions": [{
            "type": "subsidize", "settlement_id": 4, "gold": 2, "resources": {},
        }]}

        self.assertEqual(agent.decide(observation, NATION_CONTEXT), expected)
        self.assertEqual(agent.decide(observation, NATION_CONTEXT), expected)
        self.assertEqual(observation, original)

    def test_nation_abstains_without_funds_or_a_settlement_below_target(self):
        """Verify that the nation policy abstains without treasury funds or a settlement below the target."""
        agent = ReferenceNationAgent()
        for treasury, settlements in (
            (1, [{"settlement_id": 4, "gold": 1}, {"settlement_id": 9, "gold": 2}]),
            (3, [{"settlement_id": 4, "gold": 3}]),
            (3, []),
        ):
            with self.subTest(treasury=treasury, settlements=settlements):
                result = agent.decide({"treasury": treasury, "settlements": settlements}, NATION_CONTEXT)
                self.assertEqual(result, {"kind": "abstain"})

    def test_settlement_sells_surplus_and_abstains_when_idle(self):
        """Verify that the settlement policy publishes surplus offers and abstains when it has nothing to do."""
        observation = {
            "needs_per_turn": {"Grain": 10}, "inventory": {"stored": {"Grain": 30}},
            "building_types": [], "buildings": [], "workforce": {"available": 0},
            "trade": {"market_offers": [], "known_markets": []}, "trade_partners": [], "turn": 0,
        }
        original = deepcopy(observation)
        agent = ReferenceSettlementAgent()
        expected = {"kind": "actions", "actions": [{
            "type": "publish_market_offers",
            "offers": [{"resource": "Grain", "side": "sell", "units": 10, "price_per_unit": 2}],
        }]}
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), expected)
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), expected)
        self.assertEqual(observation, original)

        observation["inventory"]["stored"]["Grain"] = 20
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), {"kind": "abstain"})
