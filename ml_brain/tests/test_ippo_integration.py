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
    def setUp(self):
        executable = "settlement_bridge.exe" if os.name == "nt" else "settlement_bridge"
        configured = os.environ.get("SETTLEMENT_BRIDGE")
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        self.bridge = Path(configured).resolve(strict=True) if configured else target / "debug" / executable
        if not self.bridge.is_file():
            self.skipTest("Build settlement_bridge or set SETTLEMENT_BRIDGE.")
        initial_threads = torch.get_num_threads()
        self.addCleanup(torch.set_num_threads, initial_threads)
        torch.set_num_threads(1)

    def test_train_save_and_run_a_full_episode_on_cpu(self):
        with TemporaryDirectory() as directory, SettlementEnvironment(self.bridge, SCENARIO) as environment:
            checkpoint = Path(directory) / "policy.pt"
            training_log = io.StringIO()
            trained = train(
                environment, checkpoint, training_log,
                TrainingConfig(steps=12, rollout_steps=8, hidden_size=16, device="cpu"),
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

    def test_mappo_parallel_training_resets_each_lane_and_reloads_locally(self):
        with TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "mappo.pt"
            scenario = Path(directory) / "short.toml"
            scenario.write_text(
                SCENARIO.read_text(encoding="utf-8").replace("turn_limit = 500", "turn_limit = 2").replace(
                    'rules_directory = ".."', f"rules_directory = {json.dumps(ROOT.as_posix())}",
                ),
                encoding="utf-8",
            )
            with SettlementEnvironment(self.bridge, scenario) as primary, SettlementEnvironment(
                self.bridge, scenario,
            ) as secondary:
                log = io.StringIO()
                summary = train(
                    primary, checkpoint, log,
                    TrainingConfig(
                        steps=10, rollout_steps=3, hidden_size=8, algorithm="mappo",
                        device="cpu", rollout_seeds=(7, 9, 11),
                    ),
                    additional_environments=(secondary,),
                )
                self.assertEqual(summary, {"steps": 10, "updates": 2, "completed_episodes": 4})
                rows = [json.loads(row) for row in log.getvalue().splitlines()]
                turns = [row for row in rows if row["event"] == "turn"]
                self.assertEqual([row["step"] for row in turns], list(range(1, 11)))
                self.assertEqual([row["turn"] for row in turns], [1, 1, 2, 2, 1, 1, 2, 2, 1, 1])
                self.assertEqual([row["scenario_seed"] for row in turns], [7, 9, 7, 9, 11, 7, 11, 7, 9, 11])

                model = load_policy(checkpoint, primary.feature_names)
                self.assertEqual(model.critic[0].in_features, len(primary.feature_names) * 3)
                with torch.inference_mode():
                    self.assertEqual(model.actor(torch.zeros(len(primary.feature_names))).ndim, 1)
                self.assertEqual(evaluate(primary, checkpoint, io.StringIO(), scenario_seed=100)["turns"], 2)
