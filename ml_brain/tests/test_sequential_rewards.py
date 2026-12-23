import unittest
from dataclasses import replace

from ml_brain.episodes.rewards import (
    POPULATION_CAP, HybridReward, PopulationReward, Reward, RewardContext, SettlementReward, ZeroReward,
)


class SequentialRewards(unittest.TestCase):
    def setUp(self):
        self.context = RewardContext(
            "settlement", 1, {"population": 100}, {"population": 750},
            {"population": 1600}, (), False, False,
        )
        self.reward = PopulationReward()

    def test_saturated_delta_and_raw_utilities(self):
        self.assertEqual(POPULATION_CAP, 1500)
        result = self.reward(self.context)
        self.assertEqual(result.value, 0.5)
        self.assertEqual(dict(result.components), {"utility_before": 0.5, "utility_after": 1})
        self.assertEqual(self.reward(replace(self.context, terminated=True)).value, 0.5)
        other = replace(self.context, initial={"population": 80}, after={"population": 1500})
        self.assertEqual(self.reward(other).value, 0.5)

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


class SettlementRewards(unittest.TestCase):
    def setUp(self):
        start = {"population": 100, "happiness": 50.0, "gold": 0}
        self.context = RewardContext("settlement", 1, start, start, start, (), False, False)
        self.reward = SettlementReward()

    def test_weighted_changes_and_reversal(self):
        end = {"population": 250, "happiness": 25.0, "gold": 1000}
        expected = 0.5 * 0.1 - 0.3 * 0.25 + 0.2 * 0.5
        self.assertAlmostEqual(self.reward(replace(self.context, after=end)).value, expected)
        self.assertAlmostEqual(self.reward(replace(self.context, before=end)).value, -expected)
        self.assertEqual(self.reward(self.context).value, 0)

    def test_population_plateau_and_diminishing_gold_returns(self):
        def gain(**values):
            after = dict(self.context.before, **values)
            return self.reward(replace(self.context, after=after)).value

        self.assertAlmostEqual(gain(population=1500), 0.5 * 1400 / 1500)
        self.assertEqual(gain(population=1500), gain(population=15000))
        self.assertAlmostEqual(gain(gold=1000), 0.1)
        self.assertAlmostEqual(gain(gold=2000), 0.2 * 2 / 3)
        self.assertAlmostEqual(gain(gold=2**64 - 1), 0.2)

    def test_unavailable_fields_do_not_reweight_other_terms(self):
        for invalid in ({}, {"happiness": None}, {"happiness": float("nan"), "gold": -1}):
            end = {"population": 400, **invalid}
            with self.subTest(end=end):
                self.assertAlmostEqual(self.reward(replace(self.context, after=end)).value, 0.1)
                self.assertAlmostEqual(self.reward(replace(self.context, before=end)).value, -0.1)

    def test_elimination_and_nation(self):
        before = {"population": 1500, "happiness": 100, "gold": 1000}
        lost = replace(self.context, before=before, after=None, terminated=True)
        self.assertAlmostEqual(self.reward(lost).value, -0.9)
        self.assertEqual(self.reward(replace(lost, role="nation")).value, 0)
