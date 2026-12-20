"""Atomic matrix persistence and paired-policy identity regression tests."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from ml_brain.episodes import td_experiment as matrix
from ml_brain.episodes import training as tr
from ml_brain.episodes.td_matrix import Game, MatrixJournal, atomic_json, export_csv, freeze, read_json


class TestJournal(TestCase):
    def test_interruption_resume_and_error(self):
        def play(payload):
            if payload == 'bad':
                raise RuntimeError('interrupted')
            return {'payload': payload}
        with TemporaryDirectory() as tmp:
            journal = MatrixJournal(tmp)
            one = Game({'key': 1}, 'first')
            two = Game({'key': 2}, 'bad')
            journal.run(one, play)
            with self.assertRaises(RuntimeError):
                journal.run(two, play)
            self.assertTrue((Path(tmp) / 'errors' / f'{two.key}.json').exists())
            resumed = MatrixJournal(tmp)
            self.assertEqual(resumed.missing([one, two]), [two])
            with self.assertRaisesRegex(ValueError, 'repeat completed'):
                resumed.run(one, play)
            with self.assertRaisesRegex(RuntimeError, 'missing 1'):
                resumed.collect([one, two])
            resumed.run(replace(two, payload='retry'), play)
            self.assertEqual([r['result']['payload'] for r in resumed.collect([one, two])], ['first', 'retry'])
            self.assertFalse((Path(tmp) / 'errors' / f'{two.key}.json').exists())

    def test_corruption_and_duplicate(self):
        with TemporaryDirectory() as tmp:
            journal = MatrixJournal(tmp)
            game = Game({'key': 1}, 7)
            journal.run(game, lambda payload: {'value': payload})
            with self.assertRaisesRegex(ValueError, 'duplicate physical'):
                journal.missing([game, game])
            with self.assertRaisesRegex(ValueError, 'unexpected'):
                journal.missing([])
            path = Path(tmp) / f'{game.key}.json'
            row = read_json(path)
            row['result']['value'] = 999
            atomic_json(path, row)
            with self.assertRaisesRegex(ValueError, 'invalid matrix artifact'):
                journal.missing([game])

    def test_invalid_result_never_commits(self):
        with TemporaryDirectory() as tmp:
            journal = MatrixJournal(tmp)
            game = Game({'key': 1}, 7)
            with self.assertRaisesRegex(ValueError, 'non-object game result'):
                journal.run(game, lambda payload: [payload])
            self.assertEqual(journal.missing([game]), [game])
            journal.run(game, lambda payload: {'value': payload})
            self.assertEqual(journal.collect([game])[0]['result'], {'value': 7})

    def test_definition_freeze(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'design.json'
            freeze(path, {'a': (1, 2)})
            freeze(path, {'a': [1, 2]})
            with self.assertRaisesRegex(ValueError, 'changed definition'):
                freeze(path, {'a': [1, 3]})


class TestIdentity(TestCase):
    def game(self, settings, policy='random', seat=0, checkpoint=None):
        return matrix._game(Path('binary'), settings, 'test', 2119, 'maphash', seat, policy,
                            {'episodes': 2}, 'identity', checkpoint=checkpoint)

    def test_only_identical_baselines_share_physical_key(self):
        a, cell_a = self.game(tr.Settings(seed=42, mode='gold'))
        b, cell_b = self.game(tr.Settings(seed=43, mode='sum'))
        self.assertEqual(a.key, b.key)
        self.assertNotEqual(cell_a, cell_b)
        c, _ = self.game(tr.Settings(seed=43, mode='sum'), 'before')
        self.assertNotEqual(a.key, c.key)
        d, _ = self.game(tr.Settings(seed=43, mode='sum'), seat=1)
        self.assertNotEqual(a.key, d.key)
        e, _ = self.game(tr.Settings(seed=43, evaluation_seed=100))
        self.assertNotEqual(a.key, e.key)
        self.assertEqual(a.payload.world_seed, c.payload.world_seed)
        self.assertEqual(a.payload.policy_seed, c.payload.policy_seed)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'checkpoint.json'
            path.write_text('first')
            f, _ = self.game(tr.Settings(seed=42), 'trained', checkpoint=path)
            self.assertEqual(a.payload.world_seed, f.payload.world_seed)
            self.assertEqual(a.payload.policy_seed, f.payload.policy_seed)
            path.write_text('different')
            g, _ = self.game(tr.Settings(seed=42), 'trained', checkpoint=path)
            self.assertNotEqual(f.key, g.key)

    def test_projection_and_export_once(self):
        requests = [self.game(tr.Settings(seed=42, mode='gold')),
                    self.game(tr.Settings(seed=43, mode='sum'))]
        results = dict(factions=[{'reward_modes': {'gold': {'mean_reward': .8},
                                                   'sum': {'mean_reward': .2}}, 'mean_reward': .1}])
        with TemporaryDirectory() as tmp, patch.object(matrix, '_play', return_value=results) as play:
            root = Path(tmp)
            records, cells, projections = matrix._execute(root, requests, map)
            self.assertEqual(play.call_count, 1)
            self.assertEqual(len(records), 1)
            self.assertEqual(len(cells), 2)
            self.assertEqual([r['result']['factions'][0]['mean_reward'] for r in projections], [.8, .2])
            self.assertEqual(matrix._execute(root, requests, map)[0], records)
            self.assertEqual(play.call_count, 1)
            export_csv(root / 'test.csv', records)
            self.assertEqual(len((root / 'test.csv').read_text().splitlines()), 2)
            with self.assertRaisesRegex(ValueError, 'duplicate logical'):
                matrix._execute(root, requests + requests[:1], map)


class TestDesign(TestCase):
    @staticmethod
    def args(**overrides):
        values = dict(profile='reference100', development=True, modes=['balanced'],
                      plan_profile='faction-v2', validation=[2115], test=[2119],
                      seeds=[1001, 1002], episodes=1, rotations=1, binary=Path('unused'))
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_heuristic_is_not_silently_pass_on_reference_profile(self):
        with patch.object(matrix, '_metadata', return_value={}):
            design, _ = matrix._design(self.args())
            self.assertIn('reference', design['policies'])
            self.assertNotIn('economic_reference', design['policies'])
            design, _ = matrix._design(self.args(plan_profile='faction-economy-v1'))
            self.assertIn('economic_reference', design['policies'])

    def test_sealed_set_cannot_be_opened_with_development_budget(self):
        with self.assertRaisesRegex(ValueError, 'preregistered seeds, budget'):
            matrix._design(self.args(development=False, validation=None, test=None,
                                     allow_sealed_test=True))

    def test_legacy_avoids_sealed_maps(self):
        with self.assertRaisesRegex(ValueError, 'sealed maps require a named profile'):
            matrix._design(self.args(profile=None, development=False, test=[3001]))
