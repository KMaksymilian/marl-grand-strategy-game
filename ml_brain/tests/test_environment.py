import os
from pathlib import Path
import unittest

from marl_env import BridgeError, SettlementEnvironment
from marl_env.metrics import summarize_turn


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "reference-trade.toml"
SELLER = 0
BUYER = 1


def opening_trade():
    def grain_offer(side):
        return {
            "resource": "Grain",
            "side": side,
            "units": 1000,
            "price_per_unit": 2,
        }

    return {
        SELLER: [
            {"type": "publish_market_offers", "offers": [grain_offer("sell")]},
        ],
        BUYER: [
            {
                "type": "order_caravan",
                "receiver_id": SELLER,
                "offers": [grain_offer("buy")],
            },
        ],
    }


class SettlementEnvironmentTest(unittest.TestCase):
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
                raise unittest.SkipTest(
                    "Build settlement_bridge with cargo or set SETTLEMENT_BRIDGE."
                )

    def test_seeded_reset_stable_agent_ids_and_no_op(self):
        with SettlementEnvironment(self.bridge, SCENARIO) as env:
            initial = env.reset(seed=2026)
            self.assertEqual(env.agent_ids, (SELLER, BUYER))
            self.assertEqual(tuple(initial), env.agent_ids)
            action_types = env.action_types
            self.assertIn("order_caravan", action_types)
            self.assertIn("construct", action_types)
            self.assertTrue(all(item["turn"] == 0 for item in initial.values()))
            self.assertTrue(all(item["last_turn"] is None for item in initial.values()))
            feature_names = env.feature_names
            encoded_initial = env.encode_observation(initial[BUYER])
            self.assertTrue(feature_names)
            self.assertEqual(len(encoded_initial), len(feature_names))
            self.assertTrue(all(isinstance(value, float) for value in encoded_initial))

            with self.assertRaises(BridgeError):
                env.step({BUYER: [{"type": "unknown_command"}]})
            first = env.step({})
            self.assertEqual(first.turn, 1)
            self.assertFalse(first.episode_ended)
            self.assertFalse(first.outcomes)
            self.assertEqual(first.attempted_actions, 0)
            self.assertEqual(first.rejected_actions, 0)
            self.assertEqual(first.rejection_rate, 0.0)
            self.assertEqual(first.observations[BUYER]["trade"]["caravans_in_transit"], 0)
            self.assertEqual(tuple(first.observations), env.agent_ids)
            self.assertEqual(env.action_types, action_types)
            self.assertEqual(env.feature_names, feature_names)
            self.assertEqual(
                len(env.encode_observation(first.observations[BUYER])), len(feature_names)
            )

            reset = env.reset(seed=2026)
            self.assertEqual(reset, initial)
            self.assertEqual(env.feature_names, feature_names)
            self.assertEqual(env.encode_observation(reset[BUYER]), encoded_initial)
            self.assertEqual(env.step({}).observations, first.observations)

    def test_500_turns_settle_a_python_order_and_report_rejected_action(self):
        with SettlementEnvironment(self.bridge, SCENARIO) as env:
            env.reset(seed=2026)
            accepted_only = env.step(opening_trade())
            self.assertEqual(accepted_only.rejected_actions, 0)
            self.assertEqual(
                accepted_only.outcomes[BUYER][0]["outcome"]["status"], "applied"
            )
            self.assertEqual(
                accepted_only.observations[BUYER]["trade"]["caravans_in_transit"], 1
            )

            initial = env.reset(seed=2026)
            actions = opening_trade()
            actions[BUYER].append({**actions[BUYER][0], "receiver_id": BUYER})
            first = env.step(actions)
            self.assertEqual(first.turn, 1)
            self.assertEqual(first.attempted_actions, 3)
            self.assertEqual(first.rejected_actions, 1)
            self.assertAlmostEqual(first.rejection_rate, 1 / 3)
            self.assertEqual(first.observations, accepted_only.observations)

            accepted, rejected = first.outcomes[BUYER]
            self.assertEqual(accepted["index"], 0)
            self.assertEqual(accepted["outcome"]["effect"]["effect"], "caravan_ordered")
            self.assertEqual(rejected["index"], 1)
            self.assertEqual(rejected["outcome"]["status"], "rejected")
            self.assertEqual(rejected["outcome"]["error"]["reason"], "trade_with_self")

            def grain_received(result):
                last_turn = result.observations[BUYER]["last_turn"]
                return last_turn["trade_received"].get("Grain", 0)

            self.assertEqual(grain_received(first), 0)
            delivery_turns = []
            total_received = 0
            total_market_volume = 0
            before = first.observations
            for turn in range(2, 501):
                result = env.step({})
                self.assertEqual(result.turn, turn)
                self.assertEqual(result.episode_ended, turn == 500)
                received = grain_received(result)
                if received:
                    delivery_turns.append(turn)
                    total_received += received
                metrics = summarize_turn(initial, before, result.observations, result.outcomes)
                self.assertGreaterEqual(metrics.reward, 0)
                self.assertLessEqual(metrics.reward, 1)
                total_market_volume += sum(
                    row.market_trade_units.get("Grain", 0)
                    for row in metrics.settlements.values()
                )
                before = result.observations

            self.assertEqual(len(delivery_turns), 1)
            self.assertEqual(total_received, 1000)
            self.assertEqual(total_market_volume, 1000)
            self.assertEqual(env.agent_ids, (SELLER, BUYER))
            with self.assertRaises(RuntimeError):
                env.step({})
