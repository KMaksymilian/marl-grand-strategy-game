"""Returns and credit assignment over real packet traces."""

from dataclasses import replace
import unittest

from ml_brain.contracts import DecisionContext
from ml_brain.episodes.rewards import Reward
from ml_brain.episodes.transitions import (
    CreditAssignment, Discount, Kind, learning_steps, settle, training_batch,
)
from ml_brain.policies.numeric import ACTION_TYPES
from ml_brain.policies.sequential import build_packet, initial_state


def bootstrapped_return(steps, future):
    for step in reversed(steps):
        future = step.reward + step.discount * future
    return future


class TransitionTest(unittest.TestCase):
    def setUp(self):
        self.obs = {"turn": 2, "nation_id": 7, "treasury": 5}
        self.context = DecisionContext(
            2, 7, "nation", ("subsidize",), 0, float("inf"),
            candidates={"subsidize": {"settlement_ids": [3], "gold_max": 5}},
        )
        self.opening = initial_state(self.obs, self.context, 3)
        self.following = initial_state(dict(self.obs, turn=3), replace(self.context, turn=3), 2)
        self.feedback = Reward(2.0, (("transfer", 2.0),), "test/1")
        self.results = ('{"accepted":true}',)

    def transfer(self, *amounts):
        script = iter(index for gold in amounts for index in (ACTION_TYPES.index("subsidize"), gold - 1))
        choice, decisions = build_packet(self.obs, self.context, 3, lambda _: next(script))
        self.assertEqual(sum(action["gold"] for action in choice["actions"]), 5)
        return decisions

    def close_packet(self, decisions, **options):
        arguments = dict(following=self.following, feedback=self.feedback, results=self.results, discount=Discount())
        arguments.update(options)
        return settle("episode", 2, ("nation", 7), decisions, self.opening, **arguments)

    def test_order_and_single_feedback(self):
        steps = self.close_packet(self.transfer(3, 2))
        self.assertEqual([s.decision_index for s in steps], list(range(7)))
        self.assertEqual([s.decision_stage for s in steps], ["type", "settlement_id", "gold"] * 2 + ["type"])
        self.assertEqual([s.kind for s in steps], [Kind.PARAMETER, Kind.PARAMETER, Kind.COMMAND] * 2 + [Kind.TURN])
        for step, successor in zip(steps, steps[1:]):
            self.assertEqual(step.next_state, successor.state)
            self.assertEqual(step.next_action_mask, successor.action_mask)
            self.assertIn(step.action.index, step.action_mask)
            self.assertEqual((step.reward, step.discount, step.feedback, step.results), (0, 1, None, ()))
        last = steps[-1]
        self.assertTrue(last.stop and last.forced)
        self.assertEqual(last.next_state, self.following)
        self.assertEqual((last.reward, last.discount, last.feedback, last.results),
                         (2, 0.99, self.feedback, self.results))

    def test_same_total_transfer_has_same_return_despite_different_lengths(self):
        for amounts in ((5,), (3, 2)):
            with self.subTest(amounts=amounts):
                steps = self.close_packet(self.transfer(*amounts))
                self.assertEqual(len(steps), 3 * len(amounts) + 1)
                selected = learning_steps(steps)
                self.assertEqual([s.decision_index for s in selected], [0, 2, 3, 5][:2 * len(amounts)])
                for trace in (steps, selected):
                    self.assertAlmostEqual(bootstrapped_return(trace, 10), 2 + 0.99 * 10)
                    self.assertEqual(sum(s.reward for s in trace), 2)

    def test_folding_preserves_nondefault_discount_and_outcome(self):
        steps = self.close_packet(self.transfer(5), discount=Discount(0.5, 0.8), owner_changed=True)
        first, last = learning_steps(steps)
        self.assertEqual(first.discount, 0.25)
        self.assertEqual(first.next_state, last.state)
        self.assertEqual((last.reward, last.discount), (1, 0.4))
        self.assertTrue(last.owner_changed)
        self.assertFalse(last.stop)
        self.assertEqual((last.feedback, last.results), (self.feedback, self.results))
        self.assertEqual(bootstrapped_return((first, last), 10), bootstrapped_return(steps, 10))

    def test_terminal_takes_priority_over_horizon(self):
        decisions = self.transfer(5)
        terminal = learning_steps(self.close_packet(decisions, following=None, truncated=True))[-1]
        self.assertTrue(terminal.terminated)
        self.assertFalse(terminal.truncated)
        self.assertEqual((terminal.discount, terminal.next_action_mask), (0, ()))
        horizon = learning_steps(self.close_packet(decisions, truncated=True))[-1]
        self.assertFalse(horizon.terminated)
        self.assertTrue(horizon.truncated)
        self.assertEqual(horizon.discount, 0.99)
        self.assertEqual(horizon.next_action_mask, self.following.head.valid_indices)

    def test_fallback_is_not_stop_or_a_learning_sample(self):
        (fallback,) = self.close_packet((), error="timeout")
        self.assertTrue(fallback.fallback)
        self.assertFalse(fallback.stop)
        self.assertIsNone(fallback.action)
        self.assertEqual(fallback.state, self.opening)
        self.assertEqual(fallback.reward, 2)
        self.assertEqual(learning_steps((fallback,)), ())
        with self.assertRaises(ValueError):
            self.close_packet(())
        with self.assertRaises(ValueError):
            self.close_packet(self.transfer(5), error="invalid_output")

    def test_entirely_forced_packet_has_no_learning_decision(self):
        context = replace(self.context, candidates={"subsidize": None})
        _, decisions = build_packet(self.obs, context, 3, lambda _: self.fail("forced"))
        self.opening = decisions[0].state
        steps = self.close_packet(decisions)
        self.assertTrue(steps[0].forced and steps[0].stop)
        self.assertEqual(learning_steps(steps), ())

    def test_no_folding_across_actors_or_packets(self):
        trace = self.transfer(5)
        with self.assertRaises(ValueError):
            self.close_packet(trace, following=replace(self.following, role="settlement"))
        steps = self.close_packet(trace)
        with self.assertRaises(ValueError):
            learning_steps(steps + (replace(steps[-1], turn_id=3, decision_index=0),))

    def test_turn_return_bootstraps_once_after_forced_stop(self):
        steps = self.close_packet(self.transfer(3, 2), truncated=True)
        calls = []

        def maximum(state):
            calls.append(state)
            return 4.0

        batch = training_batch(steps, maximum)
        self.assertEqual(calls, [self.following])
        self.assertEqual([s.decision_index for s in batch], [0, 2, 3, 5])
        self.assertEqual({s.target for s in batch}, {2 + 0.99 * 4})
        self.assertEqual(sum(s.reward for s in batch), 2)
        self.assertTrue(all(s.target is None for s in steps))
        for sample in batch:
            original = steps[sample.decision_index]
            self.assertEqual((sample.state, sample.action), (original.state, original.action))

    def test_one_step_uses_each_next_selectable_state(self):
        steps = self.close_packet(self.transfer(3, 2))
        batch = training_batch(steps, lambda state: len(state.history) + 1,
                               CreditAssignment.ONE_STEP_TD)
        self.assertEqual([s.target for s in batch], [3, 4, 6, 2 + 0.99])

    def test_terminal_and_nonlearning_packets_never_bootstrap(self):
        def unexpected(state):
            self.fail("unexpected bootstrap")

        terminal = self.close_packet(self.transfer(5), following=None)
        self.assertEqual([s.target for s in training_batch(terminal, unexpected)], [2, 2])
        fallback = self.close_packet((), error="timeout")
        for strategy in (CreditAssignment.TURN_RETURN, CreditAssignment.ONE_STEP_TD):
            self.assertEqual(training_batch(fallback, unexpected, strategy), ())
            self.assertEqual(training_batch((), unexpected, strategy), ())
            with self.assertRaises(ValueError):
                training_batch(self.close_packet(self.transfer(5)), lambda _: float("nan"), strategy)

    def test_sarsa_preserves_raw_packets_without_max_q(self):
        for packet in ((), self.close_packet((), error="timeout"),
                       self.close_packet(self.transfer(3, 2))):
            self.assertIs(training_batch(packet, lambda _: self.fail("unexpected max Q"),
                                         CreditAssignment.SARSA_LAMBDA), packet)

    def test_invalid_discounts(self):
        for values in ({"internal": -0.1}, {"environment": 1.1}, {"internal": float("nan")}, {"terminal": 0.1}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Discount(**values)
