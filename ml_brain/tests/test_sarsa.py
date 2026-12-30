"""Numerical oracle for confirmed packets, using exact-match ART to isolate credit."""

from dataclasses import replace
import unittest

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.training.rewards import Reward
from ml_brain.training.transitions import Discount, settle
from ml_brain.policies.candidates import CandidateStage
from ml_brain.encoding.rl.numeric import Head, Selection
from ml_brain.policies.sequential import Decision, DecisionState
from ml_brain.training.td_online import TDFalconLearner


class ExactEncoder:
    state_dim = action_dim = 1

    def state(self, s):
        return (s.remaining_commands / 1024,)

    def action(self, s, index):
        return (s.head.local_index(index),)

    def legal(self, s):
        return tuple(self.action(s, i) for i in s.head.valid_indices)


def state(key, actor=1, forced=False):
    head = Head(CandidateStage("type", ("stop",) if forced else ("stop", "subsidize")))
    return DecisionState("nation", actor, "{}", "{}", head, key, None)


def packet(t, reward=0., *, keys=None, actor=1, forced=False, terminal=False,
           truncated=False, period=0, owner=False, error=None, discount=Discount(),
           episode="test", index=0):
    states = [state(k, actor, forced) for k in (keys or [t])]
    decisions = tuple(Decision(s, Selection(s.head, index if s is states[-1] else 2), forced)
                      for s in states)
    steps = settle(episode, t, ("nation", actor), () if error else decisions,
                   states[0], None if terminal else state(t+1, actor),
                   Reward(reward, (), "fixture"), (), discount, truncated=truncated,
                   owner_changed=owner, error=error)
    return tuple(replace(step, control_period=period) for step in steps)


def reference(keys, rewards, gamma, lam, alpha, horizon):
    """Direct raw-unit calculation from the prefix, without a trace accumulator."""
    values = dict.fromkeys(keys, 0.)
    errors = []
    for t, key in enumerate(keys):
        successor = values[keys[t+1]] if t+1 < len(keys) else 0.
        delta = rewards[t] + gamma*successor - values[key]
        errors.append(delta)
        for k, raw in values.items():
            weight = sum((gamma*lam)**(t-i) for i in range(max(0, t-horizon+1), t+1)
                         if keys[i] == k)
            boundary = 100 if delta >= 0 else -100
            step = alpha*abs(delta)/200
            values[k] = raw + min(step*weight, max(.5, step), 1.)*(boundary-raw)
    return values, errors


class SarsaTests(unittest.TestCase):
    def setUp(self):
        self.start()

    def start(self, alpha=.5, **kwargs):
        self.events = []
        self.model = TDFalcon(Config(1, 1, state_vigilance=1., alpha_td=alpha,
                                     epsilon_start=1., epsilon_end=1., seed=0))
        self.learner = TDFalconLearner(self.model, ExactEncoder(), emit=self.events.append,
                                       trace=True, **kwargs)

    def send(self, *args, **kwargs):
        self.learner.learn_trajectory(packet(*args, **kwargs))

    @property
    def updates(self):
        return [e for e in self.events if e["event"] == "update"]

    def raw(self, key, action=0):
        return (self.model.predict_q((key/1024,), (action,))-.5)*200

    def test_reference_repeated_categories_and_nonzero_bootstraps(self):
        keys = [0, 1, 0, 2, 1, 2, 0]
        rewards = [6, -7, 3, 5, 0, -2, 10]
        for lam in (0., .6, 1.):
            with self.subTest(lam=lam):
                self.start(alpha=.3, lambda_environment=lam, trace_horizon_turns=4)
                expected, errors = reference(keys, rewards, .8, lam, .3, 4)
                for t, key in enumerate(keys):
                    self.send(t, rewards[t], keys=[key], terminal=t == len(keys)-1,
                              discount=Discount(environment=.8))
                self.assertEqual(len(self.updates), len(keys))
                for event, delta in zip(self.updates, errors):
                    self.assertAlmostEqual(event["td_error_raw"], delta)
                    self.assertAlmostEqual(event["td_error_encoded"], delta/200)
                for k, value in expected.items():
                    self.assertAlmostEqual(self.raw(k), value)
                self.assertEqual(self.model.get_metrics()["categories"], 3)

    def test_impulse_response_across_voluntary_turns(self):
        for delay, reward in [(0, 8), (1, 8), (5, 8), (5, -8), (9, 8), (10, 8), (2, 0)]:
            with self.subTest(delay=delay, reward=reward):
                self.start()
                for t in range(delay):
                    self.send(t)
                self.assertEqual(self.raw(0), 0.)
                self.send(delay, reward, terminal=True)
                strength = (.99*.95)**delay if delay < 10 else 0.
                self.assertAlmostEqual(self.raw(0), .25*strength*reward)
                self.assertAlmostEqual(self.raw(delay), .25*reward)
                self.assertEqual(self.updates[-1]["q_next_selected"], 0.)
                self.assertEqual(self.updates[-1]["active_trace_count"], min(10, delay+1))

    def test_internal_commands_then_voluntary_stop(self):
        for gamma, lam in [(1., 1.), (.8, .4)]:
            with self.subTest(gamma=gamma, lam=lam):
                self.start(lambda_internal=lam)
                self.send(0, keys=[0, 1, 2], discount=Discount(internal=gamma))
                self.send(1, 8, keys=[3], terminal=True)
                for key in range(3):
                    self.assertAlmostEqual(self.raw(key, int(key < 2)),
                                           2*.99*.95*(gamma*lam)**(2-key))
                self.assertAlmostEqual(self.raw(3), 2.)

    def test_forced_stop_and_timeout_preserve_discounted_rewards(self):
        self.send(0, -2)
        self.send(1, 4, forced=True)
        self.send(2, 3, error="timeout")
        self.send(3, -1, forced=True, terminal=True)
        self.assertAlmostEqual(self.raw(0), .25*(-2+.99*4+.99**2*3-.99**3))
        self.assertEqual(len(self.updates), 1)
        self.assertEqual(len(self.model._nodes), 1)

    def test_forced_gap_clipped_without_losing_earlier_rewards(self):
        self.send(0, 1)
        for t in range(1, 12):
            self.send(t, 1, forced=True, terminal=t == 11)
        self.assertAlmostEqual(self.raw(0), .25*sum(.99**i for i in range(10)))

    def test_partial_expiry_during_forced_gap(self):
        self.start(trace_horizon_turns=3)
        self.send(0)
        self.send(1, 2)
        self.send(2, 4, forced=True)
        self.send(3, 8, forced=True, terminal=True)
        self.assertAlmostEqual(self.raw(0), .25*.99*.95*(2+.99*4))
        self.assertAlmostEqual(self.raw(1), .25*(2+.99*4+.99**2*8))
        self.assertEqual(len(self.model._nodes), 2)

    def test_terminal_replay_requires_an_explicit_reset(self):
        self.send(0, 3, terminal=True)
        with self.assertRaises(ValueError):
            self.send(0, 3, terminal=True)
        self.assertEqual(len(self.updates), 1)
        self.learner.reset_episode("test", 0, Mode.TRAIN)
        self.send(0, 3, terminal=True)
        self.assertEqual(len(self.updates), 2)

    def test_no_double_correction_on_repeated_pending_packet(self):
        self.send(0, 3)
        self.send(1, 4)
        with self.assertRaises(ValueError):
            self.send(1, 4)
        self.assertEqual(len(self.updates), 1)
        self.send(2, forced=True, terminal=True)
        self.assertAlmostEqual(self.raw(0), .75 + .5*(.5-.75/200)*4*.99*.95)

    def test_two_environments_share_only_model(self):
        other = TDFalconLearner(self.model, ExactEncoder())
        self.send(0, 2)
        other.learn_trajectory(packet(0, 8, keys=[8]))
        self.send(1, -3, forced=True, terminal=True)
        other.learn_trajectory(packet(1, 5, forced=True, terminal=True))
        self.assertAlmostEqual(self.raw(0), .25*(2-.99*3))
        self.assertAlmostEqual(self.raw(8), .25*(8+.99*5))

    def test_truncation_resumes_with_actual_exploration_and_no_redraw(self):
        # The fixed RNG picks subsidize, whose value is lower than STOP.
        self.model.learn((1/1024,), (0,), .7)
        self.model.learn((1/1024,), (1,), .3)
        self.send(0, 3, truncated=True)
        self.assertFalse(self.updates)
        index = self.learner.select_action(state(1))
        self.assertEqual(index, 2)
        self.send(1, -10, index=index, terminal=True)
        self.assertEqual(self.model.get_metrics()["choices"], 1)
        self.assertAlmostEqual(self.updates[0]["q_next_selected"], -10.)
        self.assertAlmostEqual(self.raw(0), .25*(3-.99*10))
        self.assertEqual(len(self.updates), 2)

    def test_actor_control_period_and_episode_boundaries(self):
        self.send(0, 4)
        self.send(0, 8, keys=[8], actor=2)
        self.send(1, 2, forced=True, owner=True, terminal=True)
        self.send(2, 30, period=1, terminal=True)
        self.send(1, -3, actor=2, forced=True, terminal=True)
        self.send(0, 6, keys=[9], episode="other", terminal=True)
        self.assertAlmostEqual(self.raw(0), .25*(4+.99*2))
        self.assertAlmostEqual(self.raw(8), .25*(8-.99*3))
        self.assertAlmostEqual(self.raw(2), 7.5)
        self.assertAlmostEqual(self.raw(9), 1.5)

    def test_eval_does_not_consume_training_history(self):
        self.send(0, 4)
        self.model.mode = Mode.EVAL
        before = self.model.get_metrics()
        self.send(1, 40, terminal=True)
        self.assertEqual(before, self.model.get_metrics())
        self.assertFalse(self.updates)
        self.model.mode = Mode.TRAIN
        self.send(1, 2, forced=True, terminal=True)
        self.assertAlmostEqual(self.raw(0), .25*(4+.99*2))

    def test_bounds_and_complement_with_shared_category(self):
        for sign in (-1, 1):
            self.start(lambda_environment=1.)
            for t in range(10):
                self.send(t, 100*sign if t == 9 else 0, keys=[0], terminal=t == 9)
            self.assertEqual(self.raw(0), 50*sign)
            self.assertEqual(sum(self.model._nodes[0].value), 1.)

    def test_long_episode_bounded_history(self):
        for t in range(500):
            self.send(t, keys=[t % 11], terminal=t == 499)
            for path in self.learner.eligibility.paths.values():
                self.assertLessEqual(len(path.entries), 10)
        self.assertFalse(self.learner.eligibility.paths)
        self.assertEqual(len(self.updates), 500)
        for t, event in enumerate(self.updates):
            self.assertEqual(event["active_trace_count"], min(t+1, 10))
            for trace in event["traces"]:
                age = trace["trace_age_turns"]
                self.assertIn(age, range(10))
                self.assertAlmostEqual(trace["trace_strength"], (.99*.95)**age)
