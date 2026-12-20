"""Dry checks of the budgeted three-roster protocol, without running a world."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ml_brain.episodes import us07


class MinimumDesignTests(TestCase):
    def setUp(self):
        self.binary = Path("unused")
        with patch.object(us07, "_metadata", return_value={"source_hashes": {}}):
            self.design, self.settings = us07.plan(self.binary, us07.protocol.load())
        self.rosters = {
            seed: tuple(us07.fm.ModelRef(Path(str(seed)), str(seed), i, seed, "self-play")
                        for i in range(5))
            for seed in self.design["seeds"]
        }

    def test_paired_conditions_and_all_model_indices(self):
        jobs = list(us07.requests(self.binary, self.settings, self.design, self.rosters, "test", "id"))
        self.assertEqual(len(jobs), 100)
        self.assertEqual(len({game.key for game, _ in jobs}), 100)
        self.assertEqual(Counter(cell["policy"] for _, cell in jobs),
                         {"self-play": 60, "random": 20, "economic-reference": 20})
        conditions = {}
        for game, cell in jobs:
            spec = game.spec
            stream = spec["world_seed"], spec["policy_seed"], spec["rotation"]
            self.assertEqual(conditions.setdefault(cell["map_seed"], stream), stream)
            if cell["policy"] == "self-play":
                for i in range(5):
                    ref = spec["roster"][(i + cell["rotation"]) % 5]
                    self.assertEqual((ref["model"], ref["source_seed"]), (i, cell["seed"]))
        self.assertEqual(len(conditions), 20)
        self.assertEqual(Counter(v[2] for v in conditions.values()), {r: 4 for r in range(5)})

    def test_incomplete_validation_prevents_sealed_dispatch(self):
        with TemporaryDirectory() as output, patch.object(us07, "plan", return_value=(self.design, self.settings)), \
                patch.object(us07, "_fit"), patch.object(us07.fm, "model_refs", side_effect=self.rosters.values()), \
                patch.object(us07.fm, "execute", return_value=[]) as execute:
            with self.assertRaisesRegex(ValueError, "incomplete frozen validation"):
                us07.run(self.binary, Path(output), map, test=True)
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[0], Path(output) / "validation")
            self.assertFalse((Path(output) / "selected.json").exists())
