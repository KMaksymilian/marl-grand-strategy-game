"""Deterministic checks independent of statistical training benchmarks."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.algorithms.td_falcon import Config, Mode, Scale, TDFalcon, bounded_q
from ml_brain.algorithms.td_falcon.art import choice, complement, fuzzy_and, match, update
from ml_brain.contracts import DecisionContext
from ml_brain.episodes.transitions import CreditAssignment, Kind, Transition, training_batch
from ml_brain.policies.sequential import initial_state

S = (0.0,)
A = (0.0,)
B = (1.0,)


class FalconTest(unittest.TestCase):
    def test_art(self):
        x, w = (.25, .75), (.5, .5)
        self.assertEqual(complement(x), (.25, .75, .75, .25))
        self.assertEqual(fuzzy_and(x, w), (.25, .5))
        self.assertAlmostEqual(choice(x, w, .5), .5)
        self.assertEqual(match(x, w), .75)
        self.assertEqual(update(x, w, .5), (.375, .5))
        with self.assertRaises(ValueError):
            fuzzy_and(x, A)

    def test_bounded_q(self):
        self.assertAlmostEqual(bounded_q(.5, .8, .5), .575)
        self.assertAlmostEqual(bounded_q(.5, .2, .5), .425)
        self.assertEqual(bounded_q(1., 0., 1.), 0.)
        self.assertEqual(bounded_q(0., .8, .5), .4)

    def test_resonance_boundary_and_reset(self):
        model = TDFalcon(Config(1, 1))
        self.assertEqual(model.score_actions(S, (A, B)), (.5, .5))
        self.assertEqual(model.get_metrics()["categories"], 0)
        high = model.learn(S, A, .8)
        self.assertAlmostEqual(high, .575)
        self.assertEqual(model.predict_q((.25,), A), high)
        self.assertEqual(model.predict_q((.26,), A), .5)
        low = model.learn(S, A, .2)
        self.assertLess(low, high)
        self.assertEqual(model.predict_q(S, A), low)
        self.assertEqual(model.get_metrics()["categories"], 1)
        model.learn(S, B, .2)
        model.learn((1.,), A, .9)
        self.assertEqual(model.predict_q(S, A), low)
        self.assertLess(model.predict_q(S, B), .5)
        self.assertGreater(model.predict_q((1.,), A), .5)
        self.assertEqual(model.get_metrics()["categories"], 3)
        self.assertGreater(model.get_metrics()["rejected"], 0)

    def test_validation(self):
        for args in ({"alpha_td": 1.1}, {"state_vigilance": -.1}, {"epsilon_start": float("nan")}):
            with self.assertRaises(ValueError):
                Config(1, 1, **args)
        with self.assertRaises(ValueError):
            Config(0, 1)
        model = TDFalcon(Config(1, 1))
        for bad in (-.01, 1.01, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                model.learn(S, A, bad)
            with self.assertRaises(ValueError):
                model.predict_q((bad,), A)
            with self.assertRaises(ValueError):
                model.predict_q(S, (bad,))
        for vector in ((), (0., 0.)):
            with self.assertRaises(ValueError):
                model.learn(vector, A, .5)
        with self.assertRaises(ValueError):
            model.select_action(S, ())
        self.assertEqual(model.get_metrics()["updates"], 0)

    def test_eval_is_frozen(self):
        model = TDFalcon(Config(1, 1, epsilon_start=1., epsilon_end=1.))
        model.learn(S, (.5,), 1.)
        model.mode = Mode.EVAL
        with TemporaryDirectory() as directory:
            path = Path(directory) / "eval.json"
            model.save(path)
            before = path.read_bytes()
            self.assertEqual(model.select_action(S, (B, A)), B)
            self.assertEqual(model.select_action(S, (A, B)), A)
            with self.assertRaises(RuntimeError):
                model.learn(S, B, .1)
            model.save(path)
            self.assertEqual(path.read_bytes(), before)

    def test_exploration_and_resume(self):
        cfg = Config(1, 1, seed=13, epsilon_start=1., epsilon_end=1.)
        model = TDFalcon(cfg)

        def run(agent):
            trace = []
            for _ in range(24):
                action = agent.select_action(S, (A, B))
                trace.append((action, agent.learn(S, action, .75)))
            return trace

        trace = run(model)
        self.assertEqual({action for action, _ in trace}, {A, B})
        self.assertEqual(trace, run(TDFalcon(cfg)))
        self.assertEqual(model.get_metrics()["exploration_share"], 1.)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "agent.json"
            model.save(path)
            restored = TDFalcon.load(path)
            self.assertEqual(run(model), run(restored))
            self.assertEqual(model.get_metrics(), restored.get_metrics())
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                TDFalcon.load(path)

    def test_scale(self):
        scale = Scale(4.)
        for raw in (-4., -1., 0., 1., 4.):
            self.assertEqual(scale.encode(raw), .5 + raw / 8.)
            self.assertEqual(scale.decode(scale.encode(raw)), raw)
        with self.assertRaises(ValueError):
            Scale(0.)
        with self.assertRaises(ValueError):
            scale.encode(-5.)
        with self.assertRaises(ValueError):
            scale.decode(1.1)

    def test_raw_bootstrap_and_terminal(self):
        scale = Scale(4.)
        context = DecisionContext(2, 7, "nation", ("subsidize",), 0, float("inf"),
                                  candidates={"subsidize": {"settlement_ids": [3], "gold_max": 5}})
        state = initial_state({"turn": 2, "nation_id": 7, "treasury": 5}, context, 3)
        first = Transition("e", 2, "nation", 7, 0, state, None, state, Kind.COMMAND, 0., 1.)
        last = replace(first, decision_index=1, kind=Kind.TERMINAL,
                       reward=-1., discount=0., next_state=None)
        for strategy in (CreditAssignment.TURN_RETURN, CreditAssignment.ONE_STEP_TD):
            model = TDFalcon(Config(1, 1, initial_q=.75))

            def bootstrap(_):
                return scale.decode(model.predict_q(S, A))

            batch = training_batch((first, last), bootstrap, strategy)
            expected = -1. if strategy == CreditAssignment.TURN_RETURN else 2.
            self.assertEqual([edge.target for edge in batch], [expected, -1.])
            for edge in batch:
                model.learn(S, (float(edge.decision_index),), scale.encode(edge.target))
            self.assertLess(model.predict_q(S, B), .75)
            self.assertEqual((last.reward, last.target), (-1., None))
        turn = replace(first, kind=Kind.TURN, reward=-1., discount=.5)
        self.assertEqual(training_batch((turn,), lambda _: scale.decode(.75))[0].target, 0.)

    def test_numeric_boundaries(self):
        from ml_brain.algorithms.td_falcon.art import normalize, l1
        self.assertEqual(normalize((-2, 0, 2), -2, 2), (0., .5, 1.))
        with self.assertRaises(ValueError):
            normalize(S, 0, 0)
        self.assertEqual(l1((-1, 2)), 3)
        self.assertEqual(match(S, S), 1)
        with self.assertRaises(ValueError):
            choice(S, S, 0.)
        tiny = (1e-17,)
        self.assertEqual(update(tiny, B, 1.), tiny)
        model = TDFalcon(Config(1, 1, state_vigilance=1.))
        model.learn(S, A, .9)
        self.assertEqual(model.predict_q(S, tiny), .5)
        self.assertEqual(model.predict_q(tiny, A), .5)

    def test_tracking_resets_for_next_query(self):
        for tracking in (True, False):
            model = TDFalcon(Config(1, 1, tracking=tracking, state_share=.99))
            model.learn(S, A, .1)
            high = model.learn((.2,), B, .9)
            self.assertEqual(model.predict_q(S, B), .5 if tracking else high)
            self.assertEqual(model.predict_q((.2,), B), high)

    def test_checkpoint_corruption(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            model = TDFalcon(Config(1, 1))
            model.learn(S, A, .8)
            model.save(path)
            path.write_text(path.read_text().replace("0.575", "0.675"))
            with self.assertRaises(ValueError):
                TDFalcon.load(path)

    def test_metrics_and_schedule(self):
        model = TDFalcon(Config(1, 1, initial_q=1., epsilon_steps=2))
        for _ in range(2):
            model.select_action(S, (A, B))
            model.learn(S, A, 0.)
        metrics = model.get_metrics()
        self.assertEqual(metrics["saturation_share"], 0.)
        self.assertEqual(metrics["mean_abs_td"], .75)
        self.assertEqual(metrics["resonance_rate"], .5)
        self.assertEqual(metrics["epsilon"], .02)
