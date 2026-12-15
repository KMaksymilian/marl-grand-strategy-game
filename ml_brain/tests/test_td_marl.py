from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock

from ml_brain.contracts import DecisionContract, TurnState, TurnResponse, NationDecisionResult
from ml_brain.episodes.marl import MarlEnvironment
from ml_brain.environment import StepRejected, StepOutcomeUnknown
from ml_brain.policies.plans import RandomAgent


def state(turn, *ids):
    return TurnState(turn, 2, turn == 2,
                     {i: {"nation_id": i, "turn": turn, "settlements": [], "treasury": 0} for i in ids},
                     {}, (), (), DecisionContract(3, 5, {i: {"subsidize": None} for i in ids}, {}))


class TestTransitions(TestCase):
    def setUp(self):
        self.engine = Mock()
        self.engine.reset.return_value = state(0, 0, 1)
        self.engine.step.side_effect = [
            TurnResponse(state(1, 0), (), (), {"owner_changes": [], "extinct_nation_ids": [1]}),
            TurnResponse(state(2, 0), (), (), {"owner_changes": [], "extinct_nation_ids": []})]
        self.reward = Mock(return_value={"reward": 0.1})
        self.env = MarlEnvironment(self.engine, self.reward)
        self.env.reset(42)

    def choose(self, workers=1):
        return self.env.choose({i: lambda d, i=i: RandomAgent(i).choose(d.options)
                                for i in self.env.active}, workers)

    def test_one_terminal(self):
        self.assertEqual(self.choose(), self.choose(2))
        first = self.env.step(self.choose())
        self.assertEqual(first[1].reason, "eliminated")
        self.assertIsNone(first[1].following)
        self.assertFalse(first[0].terminated)
        second = self.env.step(self.choose())
        self.assertEqual(list(second), [0])
        self.assertEqual(second[0].reason, "horizon")
        self.assertEqual(self.reward.call_count, 3)
        with self.assertRaises(ValueError):
            self.env.step({})

    def test_cutoff_keeps_next_actions_and_individual_rejection(self):
        self.env.cutoff = 1
        response = next(self.engine.step.side_effect)
        outcome = {"status": "rejected", "error": {"reason": "conflict"}}
        self.engine.step.side_effect = [replace(response, nation_decisions=(
            NationDecisionResult(0, ({"outcome": outcome},)),))]
        result = self.env.step(self.choose())
        self.assertTrue(result[0].truncated)
        self.assertTrue(result[0].following.options)
        self.assertEqual(result[0].info["outcomes"], [outcome])
        self.assertTrue(result[1].terminated)
        self.assertFalse(self.env.active)

    def test_no_reward_on_failure(self):
        for exc in (StepRejected("stale_turn", "stale", 0), StepOutcomeUnknown()):
            self.engine.step.side_effect = exc
            with self.assertRaises(type(exc)):
                self.env.step(self.choose())
        self.reward.assert_not_called()
