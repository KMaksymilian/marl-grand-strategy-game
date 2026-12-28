"""Regression for a delayed cash flow with a fresh voluntary choice every turn."""

import unittest

from ml_brain.scripts.sarsa_continuous import trial


class ContinuousDecisionTest(unittest.TestCase):
    def test_credit_and_held_out_preferences(self):
        for delay in (2, 5, 9):
            for balanced in (True, False):
                with self.subTest(delay=delay, balanced=balanced):
                    run = trial(delay, balanced)
                    self.assertEqual(run["pre"]["correct"], 6)
                    self.assertEqual(run["post"]["correct"], 12)
                    self.assertEqual(run["post"]["controls_tied"], 6)
                    for counts in run["coverage"].values():
                        self.assertGreater(min(counts), 0)
                        if balanced:
                            self.assertEqual(counts, [8, 8])
                    for cash in (-1, 0, 1):
                        sample = run["examples"][str(cash)]
                        self.assertEqual(len(sample["actions"]), delay+1)
                        updates = sample["updates"]
                        self.assertEqual([u["reward_raw"] for u in updates], [0]*delay+[cash])
                        first = updates[-1]["traces"][0]
                        self.assertEqual(first["turn"], 0)
                        self.assertEqual(first["trace_age_turns"], delay)
                        self.assertAlmostEqual(first["q_before"], .5)
                        self.assertAlmostEqual(first["q_after"],
                                               .5 + .5*.5*cash/200*(.99*.95)**delay)
