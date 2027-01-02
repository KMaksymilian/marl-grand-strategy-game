import json
import os
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ml_brain.training import batch


class PlanTest(unittest.TestCase):
    def test_continental_training_preset(self):
        root = Path(__file__).resolve().parents[2]
        config = root / "scenarios/experiments/td-falcon-continental.json"
        plan = batch.Plan(**json.loads(config.read_text()))
        with (root / plan.scenario).open("rb") as stream:
            scenario = tomllib.load(stream)
        self.assertEqual(plan.turns, scenario["turn_limit"])
        self.assertEqual(plan.turn_budget, 0)
        self.assertLess(plan.actor, len(scenario["settlements"]))
        self.assertEqual(plan.max_categories, 8192)
        self.assertEqual(plan.backend, "cuda")
        with TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, "requires a CUDA"):
            batch.run("train", Path(temp) / "run", config, until=1, backend="cpu")

    def test_sarsa_plan(self):
        plan = batch.Plan(gamma_turn=.75, lambda_environment=0, lambda_internal=.8)
        self.assertEqual(plan.backend, "cpu")
        self.assertEqual(batch.trace_options(plan),
                         dict(lambda_environment=0, lambda_internal=.8, trace_horizon_turns=10))
        for invalid in (dict(bins=8), dict(command_limit=4), dict(lambda_environment=-.1), dict(lambda_internal=1.1),
                        dict(trace_horizon_turns=0), dict(trace_horizon_turns=True),
                        dict(max_categories=0), dict(max_categories=True)):
            with self.assertRaises(ValueError):
                batch.Plan(**invalid)

    def test_splits_and_config(self):
        for i in range(10):
            self.assertEqual([batch.derive(3, k, i) >> 30 for k in ("train", "validation", "test")],
                             [0, 1, 2])
        for option in ("turns", "checkpoint_every", "validation", "episodes"):
            with self.assertRaises(ValueError):
                batch.Plan(**{option: 0})


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class RecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "experiment"
        self.cfg = self.root.with_suffix(".json")
        self.cfg.write_text(json.dumps(dict(episodes=3, turns=2, eval_every=0, turn_budget=3,
                                            epsilon_start=.1, epsilon_end=.1, validation=1, max_categories=2)))
        batch.run("train", self.root, self.cfg, until=1)

    def test_failure_retry_and_budget(self):
        with patch.object(batch, "run_episode", side_effect=RuntimeError("bridge down")):
            with self.assertRaisesRegex(RuntimeError, "bridge down"):
                batch.run("resume", self.root)
        log = self.root / "episodes.jsonl"
        with log.open("ab") as out:
            out.write(b"partial")
        with patch.object(batch.TDFalcon, "save", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                batch.run("resume", self.root)
        self.assertEqual(batch.read(self.root)[0]["episode"], 1)
        (self.root / "cp-2").mkdir()
        batch.run("resume", self.root)
        state, model = batch.read(self.root)
        self.assertEqual((state["turns"], state["next_episode"]), (3, 3))
        self.assertAlmostEqual(model.epsilon, .1)
        self.assertEqual(state["counters"]["categories"], 2)
        self.assertGreater(state["counters"]["capacity_rejections"], 0)
        rows = list(map(json.loads, log.read_text().splitlines()))
        self.assertEqual([r["episode"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["final"], rows[1]["initial"])
        self.assertEqual(sum(r["changes"]["updates"] for r in rows), state["counters"]["updates"])
        self.assertTrue(all(r["telescopes"] and r["reason"] == "truncated" for r in rows))
        batch.run("eval", self.root)
        self.assertEqual(batch.read(self.root)[0], state)
        copy = self.root.parent / "replay"
        batch.replay(self.root, copy, 2)
        self.assertEqual(batch.read(copy)[0]["model_hash"], state["model_hash"])

    def test_soft_deadline(self):
        with patch.object(batch, "perf_counter", side_effect=[0, 0, 1, 2]):
            result = batch.run("resume", self.root, seconds=1)
        self.assertEqual(result["status"], "time_budget")
        self.assertEqual(batch.read(self.root)[0]["episode"], 2)

    def test_corruption_and_import(self):
        dest = self.root.parent / "new"
        batch.run("fine-tune", dest, self.cfg, until=0, source=self.root)
        loaded = batch.read(dest)[1]
        self.assertEqual(batch.read(dest)[0]["updates"], 0)
        self.assertEqual(loaded.get_metrics()["choices"], 0)
        self.assertEqual(loaded._nodes, batch.read(self.root)[1]._nodes)
        path = self.root / "cp-1"
        for name in ("manifest.json", "model.json"):
            file = path / name
            original = file.read_bytes()
            file.write_bytes(original[:30])
            with self.assertRaises(ValueError):
                batch.read(self.root)
            file.write_bytes(original)
        (self.root / "episodes.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "incomplete metrics"):
            batch.read(self.root)
