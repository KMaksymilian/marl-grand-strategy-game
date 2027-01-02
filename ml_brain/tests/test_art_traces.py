import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon, bounded_q


class ArtTraceTests(unittest.TestCase):
    def test_full_pool_keeps_rows_and_historical_credit_after_resume(self):
        model = TDFalcon(Config(1, 1, max_categories=2, state_vigilance=1.))
        for state in (0., .5):
            model.learn([state], [0.], .5)
        pairs = [([0.], [0.], .5), ([1.], [0.], 1.)]
        history, current = model.correct_traces(pairs, .2)
        self.assertGreater(history[2], history[1])
        self.assertEqual(current, (None, .5, .5))
        self.assertEqual(model.predict_q([.5], [0.]), .5)
        self.assertEqual(model._memory.capacity, 2)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "model.json"
            model.save(path)
            resumed = TDFalcon.load(path)
            for copy in (model, resumed):
                copy.correct_traces(pairs, .2)
                copy.learn([.5], [0.], 1.)
                self.assertGreater(copy.predict_q([.5], [0.]), .5)
                metrics = copy.get_metrics()
                self.assertEqual(metrics["capacity_rejections"], 2)
                self.assertEqual(metrics["categories"], 2)
                self.assertEqual(metrics["replacements"], 0)
            self.assertEqual(resumed._nodes, model._nodes)
            self.assertEqual(resumed.get_metrics(), model.get_metrics())

    def test_reversal_after_checkpoint(self):
        from ml_brain.scripts.p1_stability import trial
        run = trial("cpu", 42)
        self.assertEqual([s["choice"] for s in run["stages"]], [0, 1])
        self.assertEqual(run["metrics"]["categories"], 2)
        self.assertEqual(run["metrics"]["saturation_share"], 0.)
        self.assertEqual(run["stages"], trial("cpu", 42, resume=False)["stages"])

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

    def test_cuda_batched_rematch_against_cpu(self):
        try:
            import torch
        except ImportError:
            self.skipTest("requires PyTorch")
        if not torch.cuda.is_available():
            self.skipTest("requires CUDA")
        for vigilance in (.75, 1.):
            models = [TDFalcon(Config(1, 1, backend=b, state_vigilance=vigilance))
                      for b in ("cpu", "cuda")]
            pairs = []
            for j in range(24):
                pairs.append(([(j % 5)/4], [j % 2], 1.))
                outcomes = [m.correct_traces(pairs[-10:], (-1)**j*.04) for m in models]
                self.assertEqual(*outcomes)
                self.assertEqual(models[0]._nodes, models[1]._nodes)

    def test_grouped_device_values_match_scalar_rule_and_checkpoint(self):
        import torch
        from math import fsum
        from ml_brain.algorithms.td_falcon.model import _bounded_step

        for backend in ("cpu", "cuda") if torch.cuda.is_available() else ("cpu",):
            with self.subTest(backend=backend), TemporaryDirectory() as temp:
                model = TDFalcon(Config(1, 1, backend=backend, alpha_td=.375))
                for state in (0., 1.):
                    model.learn([state], [0.], state)
                pairs = [([0.], [0.], .1), ([1.], [0.], .9), ([0.], [0.], .2)]
                strengths = (fsum((.1, .2)), .9)
                for delta in (.31, -.73, 4., -8., 0.):
                    expected = [_bounded_step(n.value[0], delta, .375, weight)
                                for n, weight in zip(model._nodes, strengths, strict=True)]
                    steps = model.correct_traces(pairs, delta, adapt=False)
                    self.assertEqual([s[2] for s in steps], [expected[0], expected[1], expected[0]])
                    self.assertEqual(model._memory.value[:2].tolist(),
                                     [[q, 1.-q] for q in expected])
                path = Path(temp) / "model.json"
                model.save(path)
                self.assertEqual(TDFalcon.load(path)._nodes, model._nodes)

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
