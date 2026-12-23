"""Compare the batched decision path against the original scalar search."""
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.algorithms.td_falcon.art import Category, complement, search, winners
from ml_brain.scripts.art_benchmark import DualRoleEnvironment, SCENARIO, SEED, opening


class Scalar(TDFalcon):
    def score_actions(self, state, actions):
        return tuple(self.predict_q(state, a) for a in actions)


class TestArtBatch(unittest.TestCase):
    def compare(self, model, state, actions):
        s = complement(state)
        encoded = tuple(map(complement, actions))
        expected = tuple(search(model._nodes, s, a, model.config)[0] for a in encoded)
        self.assertEqual(expected, winners(model._nodes, s, encoded, model.config))
        scores = tuple(model.predict_q(state, a) for a in actions)
        self.assertEqual(scores, model.score_actions(state, actions))
        self.assertEqual(max(scores), max(model.score_actions(state, actions)))

    def test_threshold_ties_misses_and_empty(self):
        for tracking in (True, False):
            for threshold in (.5, 1.):
                model = TDFalcon(Config(1, 1, tracking=tracking, state_vigilance=threshold,
                                        action_vigilance=threshold))
                for i in range(3):
                    self.compare(model, (0,), [(0,), (.5,), (1,), (0,)])
                    self.compare(model, (1,), [(0,), (.5,)])
                    model._nodes.append(Category(complement((.5,)), complement((0,)),
                                                 complement((i/3,))))

    def test_training_and_reload(self):
        for seed in range(5):
            rng = Random(seed)
            config = Config(3, 1, tracking=bool(seed % 2), state_vigilance=rng.random(),
                            state_share=rng.random(), action_vigilance=rng.random(),
                            state_beta=rng.random(), action_beta=rng.random(), seed=seed)
            model, baseline = TDFalcon(config), Scalar(config)
            with TemporaryDirectory() as folder:
                a, b = Path(folder)/"a", Path(folder)/"b"
                for i in range(24):
                    x = tuple(rng.random() for _ in range(3))
                    actions = [(rng.random(),) for _ in range(rng.randint(1, 16))]
                    self.compare(model, x, actions)
                    index = baseline.select_index(x, actions)
                    self.assertEqual(index, model.select_index(x, actions))
                    y = rng.random()
                    self.assertEqual(model.learn(x, actions[index], y),
                                     baseline.learn(x, actions[index], y))
                    self.compare(model, x, actions)
                    if i in (12, 23):
                        model.save(a)
                        baseline.save(b)
                        self.assertEqual(a.read_bytes(), b.read_bytes())
                        model = TDFalcon.load(a)
                        self.compare(model, x, actions)

    @unittest.skipUnless(os.getenv("SIMULATION_BRIDGE"), "requires simulation bridge")
    def test_real_openings(self):
        with DualRoleEnvironment(os.environ["SIMULATION_BRIDGE"], SCENARIO, command_limit=3) as env:
            turn = env.reset(SEED)
        for role in ("nation", "settlement"):
            x, actions = opening(turn, role)
            model = TDFalcon(Config(len(x), len(actions[0]), action_vigilance=.999))
            for action in actions:
                model.learn(x, action, .8)
                self.compare(model, x, actions)
