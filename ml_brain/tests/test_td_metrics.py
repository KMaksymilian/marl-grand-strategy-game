import unittest

from ml_brain.episodes.td_metrics import paired_bootstrap, summarize


def row(reason=None, **options):
    r = dict(reason=reason, reward=0.5, g=0.5, n=0.8, p=0.8, coverage={"Bread": 0.6},
             min_coverage=0.6, happiness=50, population=96, population_ratio=0.96,
             gold=48000, gold_per_capita=500)
    r.update(options)
    return r


class SummaryTest(unittest.TestCase):
    def test_inclusive_gates_and_p_not_population_ratio(self):
        rows = [row(min_coverage=0.49), row(), row(), row(), row("horizon")]
        result = summarize(rows, 5, 0.9)
        self.assertTrue(result["success"])
        self.assertAlmostEqual(result["critical_deficit_rate"], 0.2)
        self.assertEqual(result["low_happiness_rate"], 0)
        rows[-1]["p"] = 0.79
        self.assertFalse(summarize(rows, 5, 0.9)["success"])

    def test_elimination_zero_padding_and_raw_missing(self):
        last = row("eliminated", reward=0, g=0, n=0, p=0, min_coverage=0, coverage={},
                   population=0, gold=0, happiness=None, lost_settlements=1)
        result = summarize([row(), row(), last], 10, 0.5)
        self.assertFalse(result["survived"])
        self.assertEqual(result["mean_reward"], 0.1)
        self.assertEqual(result["discounted_return"], 0.75)
        self.assertEqual(result["critical_deficit_rate"], 0.8)
        self.assertEqual(result["median_gold"], 48000)
        self.assertIsNone(result["final_population"])
        self.assertIsNone(result["final_gold"])
        self.assertEqual(result["lost_settlements"], 1)
        self.assertEqual(result["goods"]["Bread"]["demand_turns"], 2)

    def test_cutoff_is_observed_only(self):
        result = summarize([row("cutoff")], 100, 0.95)
        self.assertEqual(result["mean_reward"], 0.5)
        self.assertFalse(result["success"])
        for rows in ([], [row()], [row("horizon")], [row("eliminated"), row("cutoff")]):
            with self.assertRaises(ValueError):
                summarize(rows, 100, 0.95)

    def test_crossed_clusters_resample_common_maps(self):
        blocks = {2: {"a": {0: 1, 1: 1}, "b": {0: 0, 1: 0}},
                  1: {"a": {1: 0, 0: 0}, "b": {0: 0, 1: 0}}}
        estimate = paired_bootstrap(blocks)
        self.assertEqual(estimate["mean"], 0.25)
        self.assertEqual(estimate, paired_bootstrap(dict(reversed(blocks.items()))))
        # Both selected training seeds and both sampled maps can land on the positive cell.
        self.assertEqual((estimate["low"], estimate["high"]), (0, 1))
        for bad in ({}, {1: {}}, {1: {"a": []}}, {1: {"a": [float("nan")]}},
                    {1: {"a": [1]}, 2: {"b": [1]}},
                    {1: {"a": {0: 1}, "b": {1: 1}}}, {1: {"a": [1], "b": [1, 1]}}):
            with self.assertRaises(ValueError):
                paired_bootstrap(bad)

    def test_report_materials_and_recompute_rewards_per_turn(self):
        first = row(g=0., n=1., p=1., production_by_good={"Bread": 4},
                    material_losses_by_good={"Bread": 2}, market_trade_units_by_good={"Wood": 7})
        last = row("horizon", g=1., n=0., p=1., production_by_good={"Bread": 3, "Wood": 5},
                   material_losses_by_good={"Wood": 2}, market_trade_units_by_good={"Wood": 3})
        result = summarize([first, last], 2, 0.5)
        self.assertEqual(result["production_by_good"], {"Bread": 7, "Wood": 5})
        self.assertEqual(result["material_loss_units"], 4)
        self.assertEqual(result["market_trade_units"], 10)
        self.assertEqual(result["reward_modes"]["balanced"]["mean_reward"], 0)
        self.assertEqual(result["reward_modes"]["gold"]["discounted_return"], 0.5)
        del last["material_losses_by_good"]
        self.assertIsNone(summarize([first, last], 2, 0.5)["material_loss_units"])
