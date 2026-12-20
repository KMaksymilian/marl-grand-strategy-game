import json
import unittest

from ml_brain.episodes import eval_protocol
from ml_brain.episodes.eval_summary import CONTROLS, METRICS, summarize


def grid():
    config = eval_protocol.load()
    profile = config["profiles"]["thesis500"]
    arms = [("self-play", seed) for seed in config["training_seeds"]]
    arms.extend((control, None) for control in CONTROLS)
    for index, row in enumerate(profile["maps"]["test"]):
        for policy, seed in arms:
            seat = dict.fromkeys(METRICS, 0)
            seat.update(reason="horizon", survived=True, success=False, decisions=500,
                        population_ratio=1., loss_detail_complete=True, trade_detail_complete=True)
            seats = [seat.copy() for _ in range(5)]
            if seed is not None:
                seats[3].update(mean_n=.5)
                seats[4].update(reason="eliminated", survived=False, decisions=42, population_ratio=None)
            result = dict(map_seed=row["seed"], map_hash=row["geometry"], turns=500,
                          world_seed=index, policy_seed=2 * index, factions=seats)
            yield dict(policy=policy, seed=seed, map_seed=row["seed"], rotation=index % 5,
                       result=result)


class SummaryTests(unittest.TestCase):
    def test_matched_game_means_and_counts(self):
        report = summarize(list(reversed(list(grid()))))
        json.dumps(report, allow_nan=False)
        self.assertEqual(report["games"], 100)
        self.assertEqual(report["descriptive"]["random"]["mean_n"]["count"], 20)
        trained = report["descriptive"]["self-play"]
        self.assertEqual(trained["population_ratio"]["count"], 60)
        self.assertAlmostEqual(trained["population_ratio"]["mean"], .8)
        self.assertAlmostEqual(trained["mean_n"]["median"], .1)
        for comparison in report["paired"].values():
            self.assertAlmostEqual(comparison["population_ratio"]["mean"], -.2)
            self.assertAlmostEqual(comparison["mean_n"]["low"], .1)
            self.assertEqual(comparison["mean_n"]["seeds"], 3)
            self.assertEqual(comparison["mean_n"]["maps"], 20)

    def test_missing_duplicate_unpaired_or_mismatched_map(self):
        rows = list(grid())
        with self.assertRaisesRegex(ValueError, "incomplete"):
            summarize(rows[:-1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            summarize(rows + [rows[-1]])
        for key in ("world_seed", "policy_seed", "map_seed", "map_hash"):
            broken = dict(rows[1], result={**rows[1]["result"], key: 9999})
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize([rows[0], broken])
        with self.assertRaisesRegex(ValueError, "rotation"):
            summarize([dict(rows[0], rotation=1)])

    def test_rejects_missing_telemetry_and_short_games(self):
        for key, value in (("material_loss_units", None), ("market_trade_units", float("nan")),
                           ("decisions", 499), ("trade_detail_complete", False)):
            rows = list(grid())
            rows[0]["result"]["factions"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize(rows)
