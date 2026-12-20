"""Opt-in real-bridge checks for NFR-03 and the exposed-state part of NFR-04.

PowerShell: $env:EVAL_BRIDGE='target/release/simulation_bridge.exe'
Then: python -m unittest ml_brain.tests.test_eval_runner_integration -v
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from ml_brain.episodes.training import Settings, episode, export_evaluation, load, train_run

BRIDGE = os.environ.get("EVAL_BRIDGE")


@skipUnless(BRIDGE, "set EVAL_BRIDGE to run headless Rust integration")
class TestEvalRunnerIntegration(TestCase):
    def test_cpu_ten_settlements_frozen(self):
        settings = Settings(scenario="ml_brain/tests/fixtures/brains/continental-ten.toml", settlements=10)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            train_run(BRIDGE, root, settings, 1)
            export_evaluation(root / "checkpoint-1.json", BRIDGE, root / "portable.json")
            restored, models, _ = load(root / "portable.json", BRIDGE, evaluation=True)
            before = [m.dump() for m in models]
            result = episode(BRIDGE, 2114, 2026, 99, restored, {0: models[0]})
            self.assertEqual(restored.settlements, 10)
            self.assertEqual((result["turns"], result["transitions"]), (100, 500))
            self.assertEqual(before, [m.dump() for m in models])
            self.assertTrue(result["final_observation_sha256"])
            print("CPU10 frozen:", result["final_observation_sha256"], result["turns"], result["transitions"])

    def test_three_deterministic_500_turn_runs(self):
        settings = Settings(scenario="scenarios/continental-evaluation.toml", horizon=500,
                            train_maps=(3006,), train_world_seed=None)
        results = []
        for _ in range(3):
            outcome = episode(BRIDGE, 3006, 2026, 99, settings, {}, references=range(5))
            self.assertEqual(outcome["turns"], 500)
            for faction in outcome["factions"]:
                for name in tuple(faction):
                    if name.endswith("_ms"):
                        del faction[name]
            results.append(outcome)
        self.assertEqual(results, [results[0]] * 3)
        print("500-turn deterministic exposed-state hash:", results[0]["final_observation_sha256"])
