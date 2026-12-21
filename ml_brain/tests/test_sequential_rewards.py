import unittest
from dataclasses import replace

from ml_brain.episodes.rewards import (
    HybridReward, PopulationReward, Reward, RewardContext, ZeroReward,
)


class SequentialRewards(unittest.TestCase):
    def setUp(self):
        self.context = RewardContext(
            "settlement", 1, {"population": 100}, {"population": 75},
            {"population": 160}, (), False, False,
        )
        self.reward = PopulationReward()

    def test_saturated_delta_and_raw_utilities(self):
        result = self.reward(self.context)
        self.assertEqual(result.value, 0.5)
        self.assertEqual(dict(result.components), {"utility_before": 0.5, "utility_after": 1})
        self.assertEqual(self.reward(replace(self.context, terminated=True)).value, 0.5)

    def test_missing_data_or_zero_baseline(self):
        for changes in (dict(initial=None), dict(initial={"population": 0}),
                        dict(before={}), dict(after=None), dict(after={"population": -1}),
                        dict(role="nation")):
            with self.subTest(changes=changes):
                result = self.reward(replace(self.context, **changes))
                self.assertEqual(result.value, 0)
                self.assertIn(("unavailable", 1), result.components)

    def test_elimination(self):
        self.assertEqual(self.reward(replace(self.context, terminated=True, after=None)).value, -0.5)

    def test_hybrid_preserves_unscaled_signals_and_versions(self):
        def team(context):
            return Reward(-8, (("cost", 8),), "cost/v1")

        hybrid = HybridReward(ZeroReward(), team, 0.25)
        result = hybrid(self.context)
        self.assertEqual(result.value, -2)
        self.assertEqual(dict(result.components)["team.cost"], 8)
        self.assertNotEqual(result.version, replace(hybrid, team_weight=1)(self.context).version)
        with self.assertRaises(ValueError):
            replace(hybrid, team_weight=1.1)

    def test_nonfinite_values_rejected(self):
        with self.assertRaises(ValueError):
            Reward(float("nan"), (), "invalid")
