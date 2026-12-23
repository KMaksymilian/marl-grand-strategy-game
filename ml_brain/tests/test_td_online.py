"""Exercise the raw-unit boundary with actual semantic vectors and Fusion ART."""

from dataclasses import replace
import unittest

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.contracts import DecisionContext
from ml_brain.episodes.rewards import Reward
from ml_brain.episodes.transitions import CreditAssignment, Discount, settle, training_batch
from ml_brain.policies.candidates import CandidateStage
from ml_brain.policies.encoding import Encoder
from ml_brain.policies.numeric import Head, Selection
from ml_brain.policies.sequential import Decision, DomainConfig, initial_state
from ml_brain.policies.td_online import TDFalconLearner


class OnlineMath(unittest.TestCase):
    def setUp(self):
        obs = {"nation_id": 1, "turn": 1, "treasury": 100, "settlements": []}
        ctx = DecisionContext(1, 1, "nation", ("subsidize",), 0, float("inf"),
                              candidates={"subsidize": {"settlement_ids": [1], "gold_max": 100}})
        self.state = s = initial_state(obs, ctx, 4, domains=DomainConfig())
        self.encoder = e = Encoder(s)
        self.model = TDFalcon(Config(e.state_dim, e.action_dim, epsilon_start=1., epsilon_end=1.))
        self.learner = TDFalconLearner(self.model, e)
        stop = s.head.valid_indices[s.head.stage.options.index("stop")]
        self.stop = Decision(s, Selection(s.head, stop), False)

    def packet(self, following=None, *, truncated=False, reward=-20):
        return settle("test", 1, ("nation", 1), (self.stop,), self.state, following,
                      Reward(reward, (), "fixture"), (), Discount(), truncated=truncated)

    def test_scale_and_frozen_targets(self):
        self.assertEqual(self.learner.max_q(self.state), 0.)
        terminal = training_batch(self.packet(), self.learner.max_q)
        self.assertEqual(terminal[0].target, -20)
        self.assertTrue(terminal[0].stop)
        self.learner.learn_trajectory(terminal)
        self.assertAlmostEqual(self.model.get_metrics()["min_q"], .475)
        self.learner.learn_trajectory(training_batch(self.packet(reward=40), self.learner.max_q))
        expected = (.475 + .5*(.7-.475)*(1-.475) - .5)*200
        with self.assertRaisesRegex(ValueError, "mode"):
            self.learner.reset_episode("again", 111, Mode.EVAL)
        self.learner.reset_episode("again", 111, Mode.TRAIN)
        self.assertEqual(self.model.mode, Mode.TRAIN)
        before = self.model.get_metrics()
        self.assertAlmostEqual(self.learner.max_q(self.state), expected)
        edge = self.packet(self.state, truncated=True)[0]
        steps = (replace(edge, reward=0, discount=1), replace(edge, decision_index=1))
        shared = training_batch(steps, self.learner.max_q)
        local = training_batch(steps, self.learner.max_q, CreditAssignment.ONE_STEP_TD)
        self.assertAlmostEqual(shared[0].target, -20+.99*expected)
        self.assertEqual(shared[0].target, shared[1].target)
        self.assertAlmostEqual(local[0].target, expected)
        self.assertEqual(local[1].target, shared[1].target)
        self.assertEqual(before, self.model.get_metrics())

    def test_atomic_validation_and_exclusions(self):
        events = []
        self.learner.emit = events.append
        first = training_batch(self.packet(), self.learner.max_q)[0]
        with self.assertRaisesRegex(ValueError, "actor_id"):
            self.learner.learn_trajectory((first, replace(first, decision_index=1, target=-101)))
        self.assertEqual(events[0]["event"], "overflow")
        self.learner.learn_trajectory((replace(first, forced=True), replace(first, error="timeout")))
        self.model.mode = Mode.EVAL
        self.learner.learn_trajectory((first,))
        self.assertEqual(self.model.get_metrics()["updates"], 0)

    def test_light_decision_and_update_skip_diagnostics(self):
        events = []
        self.learner.emit = events.append

        def forbidden(*args):
            self.fail("unexpected diagnostic call")

        self.model.get_metrics = self.model.inspect_action = self.model.recognizes_state = forbidden
        self.learner.select_action(self.state)
        self.learner.learn_trajectory(training_batch(self.packet(), self.learner.max_q))
        self.assertNotIn("duplicates", events[0])
        self.assertGreaterEqual(events[0]["select_ns"], events[0]["search_ns"])
        self.assertEqual(events[-1]["event"], "update")

    def test_sparse_ambiguous_actions(self):
        head = Head(CandidateStage("settlement_id", (999999, 999998), (2, 5), tuple(range(6))))
        state = replace(self.state, head=head)
        self.assertEqual(*self.encoder.legal(state))
        self.assertEqual({self.learner.select_action(state) for _ in range(32)}, {2, 5})

    def test_trace_does_not_change_rng_or_learning(self):
        events = []
        traced = TDFalconLearner(TDFalcon(self.model.config), self.encoder,
                                 emit=events.append, trace=True)
        for _ in range(5):
            self.assertEqual(self.learner.select_action(self.state), traced.select_action(self.state))
            for learner in (self.learner, traced):
                learner.learn_trajectory(training_batch(self.packet(self.state), learner.max_q))
        self.assertEqual(self.model.get_metrics(), traced.model.get_metrics())
        self.assertEqual(events[0]["event"], "decision")
        self.assertEqual(events[1]["bootstrap"], 0)
        self.assertTrue(events[2]["created"])
        self.assertFalse(events[-1]["created"])

    def test_large_head_is_bounded_once(self):
        stage = CandidateStage("workers", range(1, 2**40))
        state = replace(self.state, head=Head(stage))
        with self.assertRaisesRegex(ValueError, "bounded"):
            self.learner.select_action(state)
        projected = state.domains.project_stage(stage, None, {})
        state = replace(state, head=Head(projected))
        self.assertLessEqual(len(state.head.valid_indices), 16)
        self.assertIn(self.learner.select_action(state), state.head.valid_indices)
        self.assertEqual(self.learner.max_q(state), 0.)
