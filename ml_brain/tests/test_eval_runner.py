"""EVAL-01 schedule and portable checkpoint tests without simulation cost."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ml_brain.contracts import NationDecision, TurnState
from ml_brain.episodes.marl import MarlEnvironment, map_hash
from ml_brain.episodes.training import Settings, export_evaluation, initial, load, train_run, save
from ml_brain.policies.plans import Plan


class TestEvalRunner(TestCase):
    def test_map_profile_dimensions(self):
        state = TurnState(0, 500, False, {0: {"settlements": [0, 1]}, 1: {"settlements": [2, 3]}},
                          {i: {"province_id": i, "territory": []} for i in range(4)}, (), ())
        with self.assertRaises(ValueError):
            map_hash(state)
        digest = map_hash(state, horizon=500, nations=2, settlements=4)
        self.assertEqual(len(digest), 64)
        self.assertEqual(map_hash(replace(state, turn_limit=100), nations=2, settlements=4), digest)
        with self.assertRaises(ValueError):
            map_hash(state, horizon=500, nations=2, settlements=5)

    def test_schedule_resume_and_portable_checkpoint(self):
        settings = Settings(seed=1001, horizon=500, scenario="scenarios/continental-evaluation.toml",
                            train_maps=(3006, 3007), train_world_seed=None, q_init=.1, updates=False)

        def fake(binary, terrain, world, seed, settings, seats, **kwargs):
            for m in seats.values():
                m.steps += 1
            return dict(factions=[], learners=list(seats), map_hash=str(terrain))

        with TemporaryDirectory() as tmp, patch("ml_brain.episodes.training.episode", side_effect=fake):
            root = Path(tmp)
            binary = root / "bridge.exe"
            other_binary = root / "bridge-linux"
            binary.write_bytes(b"windows fake")
            other_binary.write_bytes(b"linux fake")
            train_run(binary, root / "split", settings, 1)
            train_run(binary, root / "split", settings, 2, resume=root / "split/checkpoint-1.json")
            train_run(binary, root / "continuous", settings, 3)
            saved = root / "split/checkpoint-3.json"
            self.assertEqual(saved.read_bytes(), (root / "continuous/checkpoint-3.json").read_bytes())
            actual, learners, history = load(saved, binary)
            self.assertEqual(actual, settings)
            self.assertEqual([h["map_seed"] for h in history], [3006, 3007, 3006])
            self.assertEqual(len({h["world_seed"] for h in history}), 3)
            self.assertEqual(learners[0].model.config["q_init"], .1)
            self.assertEqual(learners[0].model.weights, [])
            with self.assertRaises(ValueError):
                load(saved, other_binary)
            portable = root / "portable.json"
            export_evaluation(saved, binary, portable)
            with self.assertRaises(ValueError):
                load(portable, binary)
            alternate, models, past = load(portable, other_binary, evaluation=True)
            self.assertEqual(alternate, actual)
            self.assertEqual(models[0].dump(), learners[0].dump())
            self.assertEqual(past, history)
            data = json.loads(portable.read_text(encoding="utf-8"))
            data["portable_identity"]["schema"] = "incompatible"
            save(portable, data)
            with self.assertRaises(ValueError):
                load(portable, other_binary, evaluation=True)

    def test_reject_overlapping_schedule_and_invalid_candidate_budget(self):
        with self.assertRaises(ValueError):
            Settings(train_maps=(3006, 3006))
        with self.assertRaises(ValueError):
            Settings(candidate_limit=0)
        with self.assertRaises(ValueError):
            Settings(profile="faction-economy-v1", candidate_limit=1)

    def test_economy_and_pass_reserved_under_candidate_budget(self):
        # Economy is the tenth candidate; simple truncation drops it at both caps.
        pass_plan = Plan(NationDecision(0, ()), ())
        proposals = (pass_plan, *(Plan(NationDecision(0, ({"variant": i},)), ())
                                  for i in range(9)))
        economy = proposals[-1]
        opening = TurnState(0, 100, False, {0: {}}, {}, (), ())
        for limit in (5, 9):
            with self.subTest(limit=limit), patch("ml_brain.episodes.marl.faction", return_value=None):
                for kwargs, expected in (({}, (*proposals[:limit - 1], economy)),
                                         ({"economic_heuristics": (0,)}, (economy,)),
                                         ({"passes": (0,)}, (pass_plan,))):
                    env = MarlEnvironment(None, None, profile="faction-economy-v1",
                                          candidate_limit=limit, **kwargs)
                    env.generator = lambda view: proposals
                    env.economic_plan = lambda view: economy
                    env.p0 = {0: 100}
                    self.assertEqual(env._decisions(opening)[0].options, expected)
                env.generator = lambda view: proposals[:-1]
                with self.assertRaisesRegex(ValueError, "missing from"):
                    env._decisions(opening)
        with self.assertRaisesRegex(ValueError, "requires faction-economy-v1"):
            MarlEnvironment(None, None, economic_heuristics=(0,))

    def test_checkpoint_embedded_model_config_and_widths(self):
        settings = Settings(updates=False)
        model = initial(settings)[0].dump()
        data = dict(settings=asdict(settings), models=[model], identity={}, history=[], schedule_position=0)
        with TemporaryDirectory() as tmp, patch("ml_brain.episodes.training.identity", return_value={}):
            path = Path(tmp) / "checkpoint.json"
            save(path, data)
            load(path, Path(tmp) / "unused.exe")
            model["model"]["config"]["q_init"] = .123
            save(path, data)
            with self.assertRaisesRegex(ValueError, "configuration disagrees"):
                load(path, Path(tmp) / "unused.exe")
            model["model"]["config"]["q_init"] = settings.q_init
            model["steps"] = 1
            model["model"]["weights"] = [[[.5] * 396, [.5] * 406, [.5] * 2]]
            save(path, data)
            with self.assertRaisesRegex(ValueError, "history disagrees"):
                load(path, Path(tmp) / "unused.exe")
            data["settings"]["updates"] = True
            save(path, data)
            load(path, Path(tmp) / "unused.exe")
            model["model"]["weights"][0][0].pop()
            save(path, data)
            with self.assertRaisesRegex(ValueError, "feature schema"):
                load(path, Path(tmp) / "unused.exe")
