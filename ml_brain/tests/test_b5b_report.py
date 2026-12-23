import unittest

from ml_brain.scripts.b5b_report import materials, statistics


def trial(stage, seed, profile, welfare, worlds="fixed"):
    return dict(stage=stage, seed=seed, variant=profile, welfare=welfare,
                turns=25, episodes=10, eval_seeds=worlds)


class ReportTest(unittest.TestCase):
    def test_paired_screening_uses_same_worlds_and_seed(self):
        baseline = "compact 0.999 cuda"
        variant = "relative 0.975 cuda"
        runs = [trial("B", 1, baseline, .1), trial("B", 2, baseline, .2),
                trial("C", 2, variant, .5), trial("C", 1, variant, .2),
                trial("C", 3, variant, .9, "other"), trial("B", 3, baseline, .2)]
        summary = statistics(runs)[1]
        self.assertEqual(summary["n"], 3)
        self.assertEqual(summary["median"], .5)
        self.assertEqual(summary["pairs"], 2)
        self.assertAlmostEqual(summary["paired_delta"], .2)
        self.assertAlmostEqual(summary["paired_se"], .1)
        self.assertIsNone(runs[4]["paired_delta"])

    def test_duplicate_seed_is_not_a_replication(self):
        run = trial("B", 1, "compact 0.999 cuda", .1)
        with self.assertRaisesRegex(ValueError, "duplicate training seed"):
            statistics([run, run.copy()])

    def test_sparse_losses(self):
        rows = [dict(economy_end=dict(lost=values)) for values in ({"Wood": 4}, {})]
        self.assertEqual(materials(rows, "lost"), '{"Wood": 2.0}')
        rows[0]["economy_end"]["lost"] = None
        self.assertIsNone(materials(rows, "lost"))
