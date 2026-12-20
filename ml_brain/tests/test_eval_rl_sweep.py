from copy import deepcopy
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ml_brain.episodes import eval_protocol
from ml_brain.scripts import eval_rl_sweep as sweep


class TestSweep(TestCase):
    def setUp(self):
        self.config = eval_protocol.load()
        self.spec = sweep.design(self.config, "reference100", "faction-v2", episodes=3,
                                 variants=["baseline", "low-vigilance", "no-update"])

    def test_ofat_and_budget(self):
        self.assertEqual(self.spec["checkpoints"], [1, 3])
        self.assertEqual(self.spec["train_games"], 9)
        self.assertEqual(self.spec["validation_games"], 7)
        self.assertEqual(self.spec["world_turn_budget"], 1600)
        baseline = sweep.settings(self.spec, 1001, "baseline")
        low = sweep.settings(self.spec, 1001, "low-vigilance")
        control = sweep.settings(self.spec, 1001, "no-update")
        self.assertEqual(baseline.train_maps, low.train_maps)
        self.assertEqual(baseline.training_seeds(0), low.training_seeds(0))
        self.assertNotEqual(baseline.vigilance, low.vigilance)
        self.assertTrue(baseline.updates)
        self.assertFalse(control.updates)
        with self.assertRaises(ValueError):
            sweep.design(self.config, "reference100", "faction-v2", full=True, episodes=1)

    def test_500_maps_are_disjoint_and_sealed_design_rejected(self):
        d = sweep.design(self.config, "thesis500", "faction-v2", episodes=1)
        profile = self.config["profiles"]["thesis500"]
        self.assertEqual(d["horizon"], 500)
        used = {r["seed"] for r in d["train"] + d["validation"]}
        self.assertFalse(used & {r["seed"] for r in profile["maps"]["test"]})
        bad = deepcopy(d)
        bad["train"][0] = profile["maps"]["test"][0]
        with TemporaryDirectory() as path, patch.object(sweep, "_train") as train:
            with self.assertRaisesRegex(ValueError, "preregistered"):
                sweep.run(Path("not-a-binary"), Path(path), bad)
            train.assert_not_called()

    def test_selection_validation_only_and_ties(self):
        seed, terrain, seat = self.spec["seeds"][0], self.spec["validation"][0], self.spec["rotations"][0]
        rows = []
        for variant in (*self.spec["variants"], "initial"):
            for checkpoint in ([0] if variant == "initial" else self.spec["checkpoints"]):
                rows.append(dict(seed=seed, variant=variant, checkpoint=checkpoint,
                                 checkpoint_sha256=None if variant == "initial" else str(checkpoint),
                                 map_seed=terrain["seed"], seat=seat,
                                 metrics=dict(success=False, mean_n=.9 if variant == "no-update" else .1)))
        selection = sweep.select(rows, self.spec)
        self.assertEqual(selection["recommended_variant"], "baseline")
        self.assertEqual(selection["selection"][0]["checkpoint"], 1)
        with self.assertRaises(ValueError):
            sweep.select(rows[:-1], self.spec)
        with self.assertRaises(ValueError):
            sweep.select([*rows[:-1], rows[0]], self.spec)

    def test_telemetry_ratio_and_trailing_zeros(self):
        rows = [dict(turn=1, plans=9, unknown=3, reward=.2, q=.5, delta=-.02, categories=1),
                dict(turn=2, plans=5, unknown=1, reward=0, q=.4, delta=-.03, categories=2),
                dict(turn=3, plans=1, unknown=1, reward=0, q=.3, categories=3)]
        t = sweep.telemetry(rows)
        self.assertAlmostEqual(t["unknown_rate"], 1 / 3)
        self.assertAlmostEqual(t["abs_td_mean"], .025)
        self.assertEqual(t["zero_rewards"], 2)
        self.assertEqual(t["last_positive_turn"], 1)
        self.assertEqual(t["trailing_zero_rewards"], 2)
        self.assertEqual(t["categories"], 3)

    def test_interrupted_validation_resumes_with_manifest_and_csv(self):
        spec = sweep.design(self.config, "reference100", "faction-v2", episodes=1,
                            variants=["baseline"])
        def fake_episode(binary, map_seed, world, policy, st, learners, **kwargs):
            training = kwargs.get("train", False)
            row = spec["train" if training else "validation"][0]
            if training:
                # This fake checkpoint must have a genuine update for strict loading.
                model = learners[0]
                model.model.learn([0.] * 198, [0.] * 203, .5)
                model.steps = 1
                print(json.dumps(dict(turn=1, nation=0, reward=.2, n=.1)), file=kwargs["log"])
            return dict(map_hash=row["geometry"], turns=100, learners=[0],
                        factions=[dict(success=False, mean_n=.1)] * 5)

        with TemporaryDirectory() as path, patch.object(sweep.tr, "episode", side_effect=fake_episode) as play:
            root = Path(path)
            binary, output = root / "bridge", root / "sweep"
            binary.write_bytes(b"fixture")
            original = sweep._evaluate
            def interrupt(binary, folder, spec, key, workers):
                if key["variant"] == "initial":
                    raise RuntimeError("interruption")
                return original(binary, folder, spec, key, workers)

            with patch.object(sweep, "_evaluate", side_effect=interrupt):
                with self.assertRaisesRegex(RuntimeError, "interruption"):
                    sweep.run(binary, output, spec)
            self.assertEqual(play.call_count, 2)
            self.assertFalse((output / "selected.json").exists())
            chosen = sweep.run(binary, output, spec)
            self.assertEqual(play.call_count, 3)
            self.assertEqual(chosen, sweep.run(binary, output, spec))
            self.assertEqual(play.call_count, 3)
            manifest = sweep.read_json(output / "design.json")
            self.assertEqual(manifest["run_id"], chosen["run_id"])
            self.assertTrue(manifest["metadata"]["revision"])
            self.assertTrue(manifest["metadata"]["software"]["numpy"])
            self.assertTrue(manifest["metadata"]["software"]["python"])
            self.assertTrue(manifest["metadata"]["hardware"]["platform"])
            with (output / "validation.csv").open(newline="", encoding="utf-8") as file:
                records = list(csv.DictReader(file))
            self.assertEqual(len(records), 10)
            self.assertEqual({r["run_id"] for r in records}, {chosen["run_id"]})
            self.assertEqual(len({r["game_id"] for r in records}), 2)
            trace = output / "baseline/1001/train-0.jsonl"
            trace.write_text(trace.read_text().replace('0.2', '0.3'), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed definition"):
                sweep.run(binary, output, spec)
