import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import torch

from marl_env import SettlementEnvironment
from marl_env.ippo import TrainingConfig, evaluate, load_policy, train


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ippo-pilot.toml"


class IPPOPilotTest(unittest.TestCase):
    def test_train_save_and_run_a_full_episode_on_cpu(self):
        executable = "settlement_bridge.exe" if os.name == "nt" else "settlement_bridge"
        configured = os.environ.get("SETTLEMENT_BRIDGE")
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        bridge = Path(configured).resolve(strict=True) if configured else target / "debug" / executable
        if not bridge.is_file():
            self.skipTest("Build settlement_bridge or set SETTLEMENT_BRIDGE.")
        initial_threads = torch.get_num_threads()
        self.addCleanup(torch.set_num_threads, initial_threads)
        torch.set_num_threads(1)

        with TemporaryDirectory() as directory, SettlementEnvironment(bridge, SCENARIO) as environment:
            checkpoint = Path(directory) / "policy.pt"
            training_log = io.StringIO()
            trained = train(
                environment, checkpoint, training_log,
                TrainingConfig(steps=12, rollout_steps=8, hidden_size=16),
            )
            self.assertEqual(trained["steps"], 12)
            self.assertEqual(trained["updates"], 2)
            rows = [json.loads(row) for row in training_log.getvalue().splitlines()]
            turns = [row for row in rows if row["event"] == "turn"]
            self.assertEqual(len(turns), 12)
            self.assertTrue(all({"actions", "commands", "outcomes"} <= row.keys() for row in turns))

            model = load_policy(checkpoint, environment.feature_names)
            self.assertFalse(model.training)
            self.assertTrue(all(parameter.device.type == "cpu" for parameter in model.parameters()))
            self.assertTrue(all(not parameter.requires_grad for parameter in model.parameters()))
            with self.assertRaisesRegex(ValueError, "feature_names"):
                load_policy(checkpoint, environment.feature_names[::-1])

            eval_log = io.StringIO()
            summary = evaluate(environment, checkpoint, eval_log, scenario_seed=2026)
            self.assertTrue(environment.episode_ended)
            self.assertEqual(summary["turns"], 500)
            self.assertGreaterEqual(summary["mean_reward"], 0)
            self.assertLessEqual(summary["mean_reward"], 1)
