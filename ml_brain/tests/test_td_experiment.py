"""Protocol tests with no process, training data or benchmark dependency."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory

from ml_brain.episodes import td_experiment as matrix
from ml_brain.episodes import training as tr


class TestExperiment(TestCase):
    def test_map_overlap_and_duplicates(self):
        for validation, test in [([2114], [2120]), ([2119], [2119])]:
            with self.assertRaises(ValueError):
                matrix._maps(None, validation, test)
        with patch.object(matrix, "bridge"), patch.object(matrix, "map_hash", return_value="duplicate"):
            with self.assertRaisesRegex(ValueError, "duplicate map geometry"):
                matrix._maps(None, [2119], [2120])

    def test_selection_ignores_reward(self):
        def rank(success, n, reward):
            return matrix._rank([dict(seat=0, result=dict(factions=[
                dict(success=success, mean_n=n, mean_reward=reward)]))])
        self.assertGreater(rank(True, .8, .1), rank(False, .9, .9))
        self.assertGreater(rank(False, .8, .1), rank(False, .7, .9))

    def test_resume_rotation_and_schema(self):
        settings = tr.Settings(seed=3)
        def fake(binary, terrain, world, seed, settings, seats, **kwargs):
            for m in seats.values():
                m.steps += 1
                m.model.learn([0.] * 198, [1.] * 203, float(m.choose([0, 0], .2)))
            return dict(factions=[], learners=list(seats), map_hash="test")
        with TemporaryDirectory() as tmp, patch.object(tr, "episode", side_effect=fake):
            root = Path(tmp)
            binary = Path(__file__)
            tr.train_run(binary, root, settings, 1)
            saved = root / "checkpoint-1.json"
            with self.assertRaises(ValueError):
                tr.train_run(binary, root, tr.Settings(seed=4), 1, resume=saved)
            with self.assertRaises(ValueError), patch.object(tr.encoding, "SCHEMA", "new"):
                tr.load(saved, binary)
            tr.train_run(binary, root, settings, 1, resume=saved)
            tr.train_run(binary, root / "continuous", settings, 2)
            result = root / "checkpoint-2.json"
            self.assertEqual(result.read_bytes(), (root / "continuous" / result.name).read_bytes())
            self.assertEqual([h["learners"] for h in tr.load(result, binary)[2]], [[0], [1]])
            with self.assertRaises(FileExistsError):
                tr.train_run(binary, root, settings, 1)
