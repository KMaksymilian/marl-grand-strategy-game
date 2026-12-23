"""Matrix scheduling tests without starting a training series."""
from argparse import Namespace
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ml_brain.scripts import b5b_matrix as matrix


def schedule(stage, **changes):
    args = Namespace(stage=stage, profiles=None, finalists=None, seeds=None)
    vars(args).update(changes)
    return list(matrix.plans(args))


class MatrixTests(unittest.TestCase):
    def test_paired_validation_and_training(self):
        for stage, count in (("A", 15), ("B", 15), ("C", 18)):
            rows = schedule(stage)
            self.assertEqual(len(rows), count)
            self.assertEqual(len({p.name for p in rows}), count)
            self.assertEqual({p.validation_seed for p in rows}, {42})
            self.assertEqual({p.action_vigilance for p in rows}, {.999})
        self.assertEqual({p.backend for p in schedule("A")}, {"python", "cpu", "cuda"})
        self.assertEqual({p.seed for p in schedule("B")}, {42, 43, 44})
        self.assertEqual({p.state_vigilance for p in schedule("C")},
                         {.999, .99, .975, .95, .9, .85})

    def test_long_runs_require_explicit_finalists_and_include_control(self):
        with self.assertRaises(ValueError):
            schedule("D")
        for stage, horizon in (("D", 25), ("E", 100)):
            rows = schedule(stage, finalists=[matrix.finalist("relative:950")])
            self.assertEqual(len(rows), 6)
            self.assertEqual({p.profile for p in rows}, {"compact", "relative"})
            self.assertEqual({p.turns for p in rows}, {horizon})

    def test_completed_and_incompatible_series_are_never_overwritten(self):
        plan = schedule("A")[0]
        with TemporaryDirectory() as folder, patch.object(matrix.batch, "run") as run:
            root = Path(folder) / plan.name
            root.mkdir()
            (root / "latest").write_text(str(plan.episodes))
            (root / "config.json").write_text(json.dumps(asdict(plan)))
            matrix.execute(Path(folder), plan, False)
            (root / "config.json").write_text("{}")
            with self.assertRaises(ValueError):
                matrix.execute(Path(folder), plan, False)
            run.assert_not_called()
