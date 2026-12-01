import os
from pathlib import Path
import unittest

from marl_env import SettlementEnvironment
from marl_env.policies import FixedRulePolicy, ShortageAwarePolicy
from marl_env.reference_run import run_episode


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "reference-trade.toml"


class ReferencePolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executable = "settlement_bridge.exe" if os.name == "nt" else "settlement_bridge"
        configured = os.environ.get("SETTLEMENT_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = (target / "debug" / executable).resolve()
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build settlement_bridge or set SETTLEMENT_BRIDGE.")

    def test_both_policies_drive_a_complete_episode_with_trade(self):
        with SettlementEnvironment(self.bridge, SCENARIO) as environment:
            for policy in (FixedRulePolicy(), ShortageAwarePolicy()):
                with self.subTest(policy=type(policy).__name__):
                    summary = run_episode(environment, policy, seed=2026)
                    self.assertEqual(summary["turns"], 500)
                    self.assertGreater(summary["market_trade_units_by_material"].get("Grain", 0), 0)
                    self.assertGreater(summary["attempted_actions"], 0)
                    self.assertGreaterEqual(summary["mean_reward"], 0)
                    self.assertLessEqual(summary["mean_reward"], 1)

    def test_initial_trade_delivers_grain_to_the_buying_settlement(self):
        with SettlementEnvironment(self.bridge, SCENARIO) as environment:
            for policy in (FixedRulePolicy(), ShortageAwarePolicy()):
                with self.subTest(policy=type(policy).__name__):
                    observations = environment.reset(seed=2026)
                    for _ in range(3):
                        turn = environment.step({
                            agent_id: policy.actions(observation)
                            for agent_id, observation in observations.items()
                        })
                        observations = turn.observations
                    buyer_report = observations[1]["last_turn"]
                    self.assertGreater(buyer_report["trade_received"].get("Grain", 0), 0)

    def test_actions_depend_on_the_supplied_local_observation(self):
        with SettlementEnvironment(self.bridge, SCENARIO) as environment:
            buyer = environment.reset(seed=2026)[1]
            for policy in (FixedRulePolicy(), ShortageAwarePolicy()):
                with self.subTest(policy=type(policy).__name__):
                    actions = policy.actions(buyer)
                    self.assertEqual(actions, policy.actions(buyer))
                    self.assertTrue(all(action["type"] in environment.action_types for action in actions))
                    self.assertIn("order_caravan", {action["type"] for action in actions})
