"""Differential checks against sorted fsum search, including counters and RNG."""
from copy import deepcopy
from dataclasses import replace
from math import nextafter
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.algorithms.td_falcon.art import Category, complement, search

try:
    import torch
except ImportError:
    torch = None


class SearchReference(TDFalcon):
    """Use exact sorted search for every action, independently of tensor search."""

    def _lookup(self, state, action):
        encoded_state, encoded_action = complement(state), complement(action)
        index, rejected = search(self._nodes, encoded_state, encoded_action, self.config)
        q = self.config.initial_q if index is None else self._nodes[index].value[0]
        return encoded_state, encoded_action, index, rejected, q

    def score_actions(self, state, legal_actions):
        return tuple(self.predict_q(state, action) for action in legal_actions)


@unittest.skipUnless(torch, "requires PyTorch")
class TensorTests(unittest.TestCase):
    backend = "cpu"

    def test_thresholds_and_stable_tie(self):
        for rho in (nextafter(.75, 0), .75, nextafter(.75, 1), 1.):
            cfg = Config(1, 1, state_vigilance=rho, action_vigilance=rho)
            ref = SearchReference(cfg)
            vec = TDFalcon(replace(cfg, backend=self.backend))
            for model in ref, vec:
                model._nodes = [Category(complement((v,)), complement((v,)),
                                         complement((q,))) for v, q in ((.25, .1), (.75, .9))]
            for state in ((.5,), (.25,), (1.,)):
                actions = [(.5,), (.25,), (.75,)]
                self.assertEqual(ref.score_actions(state, actions), vec.score_actions(state, actions))
                for action in actions:
                    self.assertEqual(ref._lookup(state, action), vec._lookup(state, action))

    def test_online_and_resume(self):
        for rho, tracking in ((1., False), (.65, False), (.65, True)):
            cfg = Config(7, 3, state_vigilance=rho, action_vigilance=rho,
                         state_beta=.3, action_beta=.7, tracking=tracking)
            rng = Random(31)
            ref = SearchReference(cfg)
            vec = TDFalcon(replace(cfg, backend=self.backend))
            with TemporaryDirectory() as folder:
                path = Path(folder)/"snapshot"
                for step in range(90):
                    state = tuple(rng.random() for _ in range(7))
                    actions = [tuple(rng.random() for _ in range(3)) for _ in range(5)]
                    self.assertEqual(ref.score_actions(state, actions), vec.score_actions(state, actions))
                    index = ref.select_index(state, actions)
                    self.assertEqual(index, vec.select_index(state, actions))
                    args = state, actions[index], rng.random()
                    self.assertEqual(ref.learn_details(*args), vec.learn_details(*args))
                    self.assertEqual(ref.get_metrics(), vec.get_metrics())
                    if step == 70:
                        vec.save(path)
                        vec = TDFalcon.load(path)
                        frozen = deepcopy(vec)
                        frozen.mode = Mode.EVAL
                        frozen.select_index(state, actions)
                        with self.assertRaises(RuntimeError):
                            frozen.learn(*args)
                self.assertEqual(ref._nodes, vec._nodes)
                self.assertEqual(ref._rng.getstate(), vec._rng.getstate())
                self.assertEqual(vec._memory.rows.device.type, self.backend)
                self.assertEqual(vec._memory.rows.dtype, torch.float64)


@unittest.skipUnless(torch and torch.cuda.is_available(), "requires CUDA")
class CudaTests(TensorTests):
    backend = "cuda"
