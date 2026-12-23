"""Regression cases for separate, read-only ART diagnostics."""
import unittest

from ml_brain.scripts.b5b_matches import summarize


class MatchStats(unittest.TestCase):
    def test_misses_are_not_zero_matches(self):
        row = summarize([(None, None, None, (1.,), ("type", "stop"))])
        self.assertEqual(row["queries"], 1)
        self.assertEqual(row["hits"], 0)
        self.assertEqual(row["active"], 0)
        self.assertIsNone(row["state_p50"])
        self.assertIsNone(row["action_p90"])

    def test_active_winners_and_distinct_inputs(self):
        rows = [(0, .90, .95, (1.,), ("site", 1)),
                (0, .94, .96, (1.,), ("site", 2)),
                (1, .95, .98, (.1,), ("site", 1)),
                (1, .99, .99, (.7,), ("site", 1)),
                (None, None, None, (0.,), ("site", 2))]
        row = summarize(rows)
        self.assertEqual((row["queries"], row["hits"], row["active"], row["top_hits"]), (5, 4, 2, 2))
        self.assertEqual((row["multi_state"], row["multi_option"]), (1, 1))
        self.assertEqual((row["state_p10"], row["state_p50"], row["state_p90"]), (.90, .94, .99))
        self.assertEqual(row["action_p50"], .96)
