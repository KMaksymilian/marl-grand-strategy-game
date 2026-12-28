import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon, bounded_q
from ml_brain.algorithms.td_falcon.partition import Partitioned


class ArtTraceTests(unittest.TestCase):
    def test_reversal_after_checkpoint(self):
        from ml_brain.scripts.p1_stability import trial
        run = trial("python", 42)
        self.assertEqual([s["choice"] for s in run["stages"]], [0, 1])
        self.assertEqual(run["metrics"]["categories"], 2)
        self.assertEqual(run["metrics"]["saturation_share"], 0.)
        self.assertEqual(run["stages"], trial("python", 42, resume=False)["stages"])

    def test_direction_and_shared_weight_cap(self):
        for q, delta, expected in ((1., -.5, .75), (0., .5, .25),
                                   (1., .5, 1.), (0., -.5, 0.), (.6, 0., .6)):
            model = TDFalcon(Config(1, 1, initial_q=q))
            model.correct_traces([([0], [1], 1.)], delta)
            self.assertEqual(model._nodes[0].value, (expected, 1-expected))
            self.assertEqual(bounded_q(q, min(1., max(0., q+delta)), .5), expected)
        for count in (8, 64):
            model = TDFalcon(Config(1, 1))
            pairs = [([0], [1], 1.)]*count
            for delta in (.5, -.5)*32:
                result = model.correct_traces(pairs, delta)
                _, q, new = result[-1]
                self.assertEqual(new, q + .5*(1-q if delta > 0 else -q))
                self.assertTrue(0 < new < 1)
                self.assertEqual(len(model._nodes), 1)
                self.assertEqual(model._nodes[0].value, (new, 1-new))
                self.assertEqual(model._nodes[0].state, (0., 1.))
            for bad in (float("inf"), float("-inf"), float("nan")):
                with self.assertRaises(ValueError):
                    model.correct_traces(pairs, bad)

    def test_cuda_batched_rematch_against_scalar_search(self):
        try:
            import torch
        except ImportError:
            self.skipTest("requires PyTorch")
        if not torch.cuda.is_available():
            self.skipTest("requires CUDA")
        for vigilance in (.75, 1.):
            models = [TDFalcon(Config(1, 1, backend=b, state_vigilance=vigilance))
                      for b in ("python", "cuda")]
            pairs = []
            for j in range(24):
                pairs.append(([(j % 5)/4], [j % 2], 1.))
                outcomes = [m.correct_traces(pairs[-10:], (-1)**j*.04) for m in models]
                self.assertEqual(*outcomes)
                self.assertEqual(models[0]._nodes, models[1]._nodes)

    def test_shared_category_and_unmatched_history(self):
        model = TDFalcon(Config(1, 1, state_beta=.5))
        model.learn([.1], [1], .5)
        pairs = [([.2], [1], .6), ([1], [0], .7), ([.3], [1], 1.)]
        result = model.correct_traces(pairs, .2)
        self.assertEqual(len(model._nodes), 1)
        self.assertEqual(result[0], result[2])
        self.assertEqual(result[1], (None, .5, .5))
        self.assertAlmostEqual(result[2][2], .5 + .5 * .5 * .2 * 1.6)
        self.assertAlmostEqual(model._nodes[0].state[1], .8)
        self.assertEqual(model.get_metrics()["updates"], 2)

    def test_clamp_and_read_only(self):
        for error, expected in ((10., 1.), (-10., 0.)):
            model = TDFalcon(Config(1, 1))
            pairs = [([0], [1], 1.)]
            model.correct_traces(pairs, error)
            self.assertEqual(model._nodes[0].value, (expected, 1-expected))
            model.mode = Mode.EVAL
            with self.assertRaises(RuntimeError):
                model.correct_traces(pairs, -error)

    def test_cross_bank_and_checkpoint(self):
        backends = ["python"]
        try:
            import torch
        except ImportError:
            pass
        else:
            backends.append("cpu")
            if torch.cuda.is_available():
                backends.append("cuda")
        for backend in backends:
            with self.subTest(backend=backend), TemporaryDirectory() as tmp:
                model = Partitioned(Config(9, 1, backend=backend))
                s = [1] + [0]*8
                t = [0, 1] + [0]*7
                model.learn(s, [0], .5)
                pairs = [(s, [0], .5), (t, [1], 1.)]
                result = model.correct_traces(pairs, .25)
                self.assertEqual(result[0], (0, .5, .53125))
                self.assertEqual(result[1], (None, .5, bounded_q(.5, .75, .5)))
                if backend != "python":
                    for bank in model._banks[:2]:
                        self.assertEqual(tuple(bank._memory.value[0].tolist()), bank._nodes[0].value)
                path = Path(tmp) / "model.json"
                model.save(path)
                restored = Partitioned.load(path)
                self.assertEqual(restored.predict_q(s, [0]), .53125)
                restored.correct_traces(pairs, -.25)
                self.assertEqual(restored.predict_q(s, [0]), restored._nodes[0].value[0])
