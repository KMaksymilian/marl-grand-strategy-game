import os
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import TDFalcon
from ml_brain.scripts import paired_continental as paired
from ml_brain.training import batch
from ml_brain.training.model_registry import ModelRegistry


class PairingTest(unittest.TestCase):
    def test_world_and_bot_seeds_are_paired_and_worlds_are_held_out(self):
        scenario = Path("scenarios/continental-training.toml")
        plan = batch.Plan(scenario=str(scenario))
        identity = dict(schema="test", scenario_sha=sha256(scenario.read_bytes()).hexdigest())
        state = dict(plan=asdict(plan), episode=2, model_hash="hash", identity=identity)
        calls = []

        def arm(plan, registry, schema, world, bots, *, frozen, timeout):
            calls.append((world, bots, frozen))
            return dict(welfare_start=.5, welfare_end=.75 if frozen else .5, packet_hashes={1: str(frozen)})

        with patch.object(batch, "read", return_value=(state, object())), patch.object(paired, "_arm", arm):
            report = paired.evaluate(Path("."), pairs=3)
        self.assertEqual(len({row["seed"] for row in report["pairs"]}), 3)
        for index, row in enumerate(report["pairs"]):
            self.assertEqual(row["seed"] >> 30, 2)
            self.assertEqual(calls[2*index:2*index+2], [
                (row["seed"], row["policy_seed"], frozen) for frozen in (True, False)
            ])
            self.assertEqual(row["welfare_difference"], .25)
        self.assertEqual(report["mean_welfare_difference"], .25)
        self.assertEqual(report["pairs"][0]["differing_packet_turns"], 1)
        with patch.object(batch, "read", return_value=(state, object())) as read, patch.object(paired, "_arm", arm):
            validation = paired.evaluate(Path("."), pairs=3, split="validation", checkpoint=2)
        read.assert_called_once_with(Path("."), checkpoint=2)
        self.assertEqual([r["seed"] for r in validation["pairs"]],
                         [batch.derive(42, "validation", i) for i in range(3)])
        self.assertEqual([r["policy_seed"] for r in validation["pairs"]],
                         [batch.derive(42, "eval-bots", i) for i in range(3)])


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class FrozenEpisodeTest(unittest.TestCase):
    def test_full_horizon_on_both_arms_without_mutating_source(self):
        plan = batch.Plan(scenario="scenarios/ml-brains-evaluation.toml", turns=1)
        cfg, identity = batch.setup(plan)
        model = TDFalcon(cfg)
        before = model.get_metrics()
        registry = ModelRegistry()
        registry.register(plan.model_id, "settlement", identity["schema"], model)
        runs = [paired._arm(plan, registry, identity["schema"], batch.derive(42, "test"), 19,
                            frozen=frozen, timeout=30) for frozen in (True, False)]
        self.assertEqual([arm["turns"] for arm in runs], [6, 6])
        self.assertEqual(runs[0]["welfare_start"], runs[1]["welfare_start"])
        self.assertEqual(runs[0]["actor_fallbacks"], 0)
        self.assertEqual(model.get_metrics(), before)


if __name__ == "__main__":
    unittest.main()
