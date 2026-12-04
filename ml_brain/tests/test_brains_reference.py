"""Verify role-local reference policies and their results on the Rust bridge."""

from copy import deepcopy
import os
from pathlib import Path
import unittest

from marl_env.brains import AssignmentPolicy, DecisionContext, DualRoleEnvironment, EpisodeOrchestrator
from marl_env.brains.reference import ReferenceNationAgent, ReferenceSettlementAgent
from marl_env.policies import ShortageAwarePolicy


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"
NATION_CONTEXT = DecisionContext(0, 7, "nation", ("subsidize",), 2026, 0)
SETTLEMENT_CONTEXT = DecisionContext(0, 4, "settlement", ("publish_market_offers",), 2026, 0)


class ReferenceAgentTest(unittest.TestCase):
    def test_subsidy_uses_observed_balance_and_breaks_ties_by_id(self):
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
        agent = ReferenceNationAgent()
        for treasury, settlements in (
            (1, [{"settlement_id": 4, "gold": 1}, {"settlement_id": 9, "gold": 2}]),
            (3, [{"settlement_id": 4, "gold": 3}]),
            (3, []),
        ):
            with self.subTest(treasury=treasury, settlements=settlements):
                result = agent.decide({"treasury": treasury, "settlements": settlements}, NATION_CONTEXT)
                self.assertEqual(result, {"kind": "abstain"})

    def test_settlement_adapts_shortage_aware_actions_and_abstains_when_idle(self):
        observation = {
            "needs_per_turn": {"Grain": 10}, "inventory": {"stored": {"Grain": 30}},
            "building_types": [], "buildings": [], "workforce": {"available": 0},
            "trade": {"market_offers": [], "known_markets": []}, "trade_partners": [], "turn": 0,
        }
        original = deepcopy(observation)
        agent = ReferenceSettlementAgent()
        actions = ShortageAwarePolicy().actions(observation)
        self.assertTrue(actions)
        expected = {"kind": "actions", "actions": actions}
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), expected)
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), expected)
        self.assertEqual(observation, original)

        observation["inventory"]["stored"]["Grain"] = 20
        self.assertEqual(agent.decide(observation, SETTLEMENT_CONTEXT), {"kind": "abstain"})


class ReferenceAgentIntegrationTest(unittest.TestCase):
    def test_both_agents_submit_through_the_real_bridge(self):
        configured = os.environ.get("SETTLEMENT_BRIDGE")
        if configured:
            bridge = Path(configured).resolve(strict=True)
        else:
            executable = "settlement_bridge.exe" if os.name == "nt" else "settlement_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            bridge = target / "debug" / executable
            if not bridge.is_file():
                self.skipTest("Build settlement_bridge or set SETTLEMENT_BRIDGE.")

        assignments = AssignmentPolicy(defaults={
            "nation": "reference_nation", "settlement": "shortage_aware",
        })
        with DualRoleEnvironment(bridge, SCENARIO) as environment:
            summary = EpisodeOrchestrator(
                environment, assignments,
                nation_agents={"reference_nation": ReferenceNationAgent()},
                settlement_agents={"shortage_aware": ReferenceSettlementAgent()},
            ).run_episode(seed=2026)

        self.assertTrue(summary.completed)
        self.assertEqual(summary.final_state.turn, 1)
        (turn,) = summary.turns
        self.assertEqual([binding.agent_key for binding in turn.intent.bindings], [
            "reference_nation", "shortage_aware", "shortage_aware",
        ])
        self.assertEqual([choice.status for choice in turn.intent.choices], ["submitted"] * 3)
        result = turn.result
        self.assertIsNotNone(result)
        (nation,) = result.nation_decisions
        (subsidy,) = nation.results
        self.assertEqual(subsidy["kind"], "subsidize")
        self.assertEqual(subsidy["outcome"], {
            "status": "applied", "effect": {
                "effect": "subsidy_delivered", "settlement_id": 0, "gold": 3,
                "delivered": {}, "returned": {},
            },
        })

        self.assertEqual([row.settlement_id for row in result.settlement_decisions], [0, 1])
        for settlement in result.settlement_decisions:
            with self.subTest(settlement_id=settlement.settlement_id):
                (offers,) = settlement.results
                self.assertEqual(offers["kind"], "publish_market_offers")
                self.assertEqual(offers["outcome"]["status"], "applied")
