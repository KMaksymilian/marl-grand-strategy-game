"""Run a fixed-seed turn with the reference policies on the Rust bridge."""

import os
from pathlib import Path
import unittest

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"


class ReferenceSmokeTest(unittest.TestCase):
    def test_both_agents_submit_through_the_real_bridge(self):
        """Verify that both reference policies submit commands accepted by the Rust bridge."""
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            bridge = target / "debug" / executable
            if not bridge.is_file():
                self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

        assignments = AssignmentPolicy(defaults={
            "nation": "reference_nation", "settlement": "shortage_aware",
        })
        with DualRoleEnvironment(bridge, SCENARIO) as environment:
            summary = EpisodeOrchestrator(
                environment, assignments,
                nation_agents={"reference_nation": ReferenceNationAgent()},
                settlement_agents={"shortage_aware": ReferenceSettlementAgent()},
                policy_seed=17,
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
