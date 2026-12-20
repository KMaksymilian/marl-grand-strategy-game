import unittest

from ml_brain.episodes.eval_protocol import load, validate


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.config = load()

    def test_map_seed_overlap(self):
        profiles = self.config['profiles']
        profiles['thesis500']['maps']['test'][0]['seed'] = profiles['reference100']['maps']['train'][0]['seed']
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            validate(self.config)

    def test_geometry_overlap_even_with_different_seeds(self):
        maps = self.config['profiles']['thesis500']['maps']
        maps['test'][0]['geometry'] = maps['validation'][0]['geometry']
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            validate(self.config)

    def test_historical_seed_excluded(self):
        self.config['profiles']['thesis500']['maps']['test'][0]['seed'] = 2124
        with self.assertRaisesRegex(ValueError, 'historical'):
            validate(self.config)

    def test_historical_geometry_excluded(self):
        self.config['profiles']['thesis500']['maps']['test'][0]['geometry'] = self.config['historical_geometry']['2124']
        with self.assertRaisesRegex(ValueError, 'historical'):
            validate(self.config)

    def test_minimum_test_maps(self):
        self.config['profiles']['thesis500']['maps']['test'].pop()
        with self.assertRaisesRegex(ValueError, '20 held-out'):
            validate(self.config)

    def test_reference_horizon_not_changed(self):
        self.config['profiles']['reference100']['horizon'] = 500
        with self.assertRaisesRegex(ValueError, 'scenario horizon'):
            validate(self.config)

    def test_thesis_cannot_be_substituted_by_consistent_reference(self):
        thesis = self.config['profiles']['thesis500']
        thesis.update(horizon=100, scenario='scenarios/continental-training.toml')
        with self.assertRaisesRegex(ValueError, 'scenario horizon or profile'):
            validate(self.config)

    def test_extra_profile_rejected(self):
        self.config['profiles']['extra'] = self.config['profiles']['reference100']
        with self.assertRaisesRegex(ValueError, 'exactly reference100'):
            validate(self.config)

    def test_training_seeds_must_be_unique(self):
        self.config['training_seeds'] = [1001, 1002, 1002]
        with self.assertRaisesRegex(ValueError, 'unique training seeds'):
            validate(self.config)

    def test_at_least_three_training_seeds(self):
        self.config['training_seeds'] = [1001, 1002]
        with self.assertRaisesRegex(ValueError, 'at least three'):
            validate(self.config)

    def test_all_rotations_required(self):
        self.config['rotations'] = [0, 1, 2, 3, 3]
        with self.assertRaisesRegex(ValueError, 'five unique rotations'):
            validate(self.config)

    def test_success_thresholds_immutable(self):
        self.config['success']['mean_n'] = 0.1
        with self.assertRaisesRegex(ValueError, 'thresholds changed'):
            validate(self.config)

    def test_candidate_budget_preregistered(self):
        self.config['budget']['candidate_limits'] = [10, 100]
        with self.assertRaisesRegex(ValueError, 'candidate or checkpoint budget'):
            validate(self.config)

    def test_contract_immutable(self):
        self.config['command_limit'] = 10
        with self.assertRaisesRegex(ValueError, 'V3 with five commands'):
            validate(self.config)


if __name__ == '__main__':
    unittest.main()
