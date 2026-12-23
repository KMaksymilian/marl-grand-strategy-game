"""Regression cases for B.5B CUDA audit, including explicit host import."""
from dataclasses import replace
from io import StringIO
import json
from math import nextafter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.algorithms.td_falcon.art import Category, complement, search
from ml_brain.algorithms.td_falcon.checkpoint import _digest, read_weights
from ml_brain.scripts.td_falcon_online import Diagnostics, fine_tune
from ml_brain.tests import test_td_online

try:
    import torch
except ImportError:
    torch = None


@unittest.skipUnless(torch, "requires PyTorch")
class Boundary(unittest.TestCase):
    backend = "cpu"

    def test_lower_scoring_fallback(self):
        from ml_brain.algorithms.td_falcon.tensor import Memory
        s = complement([.5421952013742742, .7479755603790641, .05716527290748308])
        t = complement([.5841775944589712, .5028503829195136, .8527198920482854])
        a = complement([.2])
        nodes = [Category(t, a, (1., 0.)), Category(s, complement([.9]), (0., 1.))]
        cfg = Config(3, 1, state_vigilance=.6391126034383168,
                     action_vigilance=.1, backend=self.backend)
        self.assertEqual(search(nodes, s, a, cfg), (1, 1))
        memory = Memory(cfg)
        for rank in (False, True):
            self.assertEqual(memory.query(nodes, s, [a], rank=rank)[0][0], 1)

    def test_experimental_thresholds(self):
        from ml_brain.algorithms.td_falcon.tensor import Memory
        s = a = complement([1.])
        for rho in (.999, .990, .975, .950, .900, .850):
            cfg = Config(1, 1, state_vigilance=rho, action_vigilance=.999, backend=self.backend)
            for x in (nextafter(rho, 0), rho, nextafter(rho, 1)):
                for y in (nextafter(.999, 0), .999, nextafter(.999, 1)):
                    nodes = [Category(complement([x]), complement([y]), (1., 0.))]
                    ref = search(nodes, s, a, cfg)
                    memory = Memory(cfg)
                    self.assertEqual(memory.query(nodes, s, [a])[0][0], ref[0])
                    self.assertEqual(memory.query(nodes, s, [a], rank=True)[0], ref)


@unittest.skipUnless(torch and torch.cuda.is_available(), "requires CUDA")
class CudaBoundary(Boundary):
    backend = "cuda"


class Audit(unittest.TestCase):
    @unittest.skipUnless(torch, "requires PyTorch")
    def test_host_import_without_cuda(self):
        model = TDFalcon(Config(1, 1))
        model.learn([.2], [.7], .8)
        model.select_index([.2], [[.7]])
        with TemporaryDirectory() as folder, patch("torch.cuda.is_available", return_value=False):
            path = Path(folder) / "model.json"
            model.save(path)
            data = json.loads(path.read_text())
            del data["digest"]
            data["config"]["backend"] = data["numeric"]["backend"] = "cuda"
            data["digest"] = _digest(data)
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(RuntimeError, "CUDA unavailable"):
                TDFalcon.load(path)
            source, weights = read_weights(path)
            self.assertEqual(source.backend, "cuda")
            target = fine_tune(weights, replace(source, backend="cpu"))
            self.assertEqual(target.predict_q([.2], [.7]), model.predict_q([.2], [.7]))
            self.assertEqual(target._choices, 0)
            self.assertEqual(target._updates, 1)

    def test_emission_included(self):
        fixture = test_td_online.OnlineMath()
        fixture.setUp()
        now = 0

        class Sink(Diagnostics):
            def __call__(self, row):
                nonlocal now
                super().__call__(row)
                now += 1000

        sink = Sink(StringIO(), fixture.model, ("nation", 1), False)
        fixture.learner.emit = sink
        with patch("ml_brain.policies.td_online.perf_counter_ns", side_effect=lambda: now):
            fixture.learner.select_action(fixture.state)
        self.assertEqual(sink.series["select_ns"], [1000])
        self.assertEqual(sink.series["search_ns"], [0])
