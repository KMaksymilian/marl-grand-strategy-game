"""Freeze the paired benchmark's treatment rosters and physical-settlement comparison."""
import unittest

from ml_brain.scripts.flat_marl_eval import compare, roster


class PairedBenchmark(unittest.TestCase):
    def test_swapping_positions(self):
        for prefix, alternative in (("mixed", "reference"), ("duel", "previous")):
            even, odd = roster(prefix + "_even"), roster(prefix + "_odd")
            self.assertEqual(even.count("selected"), 10)
            self.assertTrue(all({x, y} == {"selected", alternative} for x, y in zip(even, odd)))
        self.assertEqual(roster("single"), ["selected"] + ["reference"] * 19)
        self.assertEqual(roster("single_source"), ["source"] + ["reference"] * 19)

    def test_pair_by_physical_id_with_verified_seeds(self):
        identity = dict(scenario_sha256="map", world_seed=8, bots_seed=9)
        base = dict(identity=identity, opening="state",
                    settlements=[dict(id=4, welfare=.25), dict(id=0, welfare=.5)])
        run = dict(base, settlements=[dict(id=0, welfare=.75), dict(id=4, welfare=.125)])
        self.assertEqual([r["delta"] for r in compare(run, base)], [.25, -.125])
        for key in identity:
            with self.assertRaises(ValueError):
                compare(dict(run, identity=dict(identity, **{key: 10})), base)
