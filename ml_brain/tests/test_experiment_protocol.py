import shutil
import tempfile
import unittest
from pathlib import Path

from marl_env.experiment_protocol import ProtocolError, load_protocol


ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "scenarios" / "experiments" / "reference.toml"


class ExperimentProtocolTests(unittest.TestCase):
    def test_expands_common_test_seeds_for_every_policy_and_checkpoint(self):
        protocol = load_protocol(REFERENCE)
        runs = protocol.expected_runs()
        self.assertEqual(len(runs), 160)
        self.assertEqual(len({run.run_id for run in runs}), len(runs))
        self.assertEqual({run.scenario_id for run in runs}, {"reference-trade"})
        self.assertEqual({run.horizon for run in runs}, {500})
        self.assertEqual(len(protocol.seeds.test), 20)
        self.assertEqual(protocol.training_seeds, (11, 12, 13))
        self.assertEqual(protocol.training_budget_steps, 10_000)
        groups = {}
        for run in runs:
            groups.setdefault((run.strategy_id, run.training_seed), set()).add(run.seed)
            self.assertEqual(run.checkpoint is None, run.training_seed is None)
            if run.checkpoint is not None:
                self.assertEqual(run.checkpoint.parent, REFERENCE.parent / "checkpoints")
        self.assertEqual(len(groups), 8)
        self.assertTrue(all(seeds == set(protocol.seeds.test) for seeds in groups.values()))
        self.assertEqual(protocol.scenarios[0].path, REFERENCE.parent.parent / "reference-trade.toml")

    def test_filters_baselines_without_moving_run_ids_between_splits(self):
        protocol = load_protocol(REFERENCE)
        selected = {"fixed-rule", "shortage-aware"}
        runs = protocol.expected_runs(strategy_ids=selected)
        self.assertEqual(len(runs), 40)
        self.assertTrue(all(run.checkpoint is None for run in runs))
        self.assertEqual(
            runs, tuple(run for run in protocol.expected_runs() if run.strategy_id in selected)
        )
        validation = protocol.expected_runs("validation", strategy_ids=selected)
        self.assertEqual({run.seed for run in validation}, set(protocol.seeds.validation))
        self.assertTrue({run.run_id for run in runs}.isdisjoint(run.run_id for run in validation))
        with self.assertRaisesRegex(ProtocolError, "known strategy"):
            protocol.expected_runs(strategy_ids=["missing"])
        with self.assertRaisesRegex(ProtocolError, "evaluation split"):
            protocol.expected_runs("train")

    def test_catches_overlaps_and_invalid_run_inputs(self):
        reference = REFERENCE.read_text(encoding="utf-8")
        cases = [
            ("version = 1", "version = true", "version must be 1"),
            ("validation = [200,", "validation = [100,", "must not overlap"),
            ("validation = [200,", "validation = [300,", "must not overlap"),
            ("train = [100,", "train = [300,", "must not overlap"),
            ("train = [100, 101,", "train = [100, 100,", "duplicate seeds"),
            ("train = [100,", "train = [-1,", "unsigned 64-bit"),
            ("horizon = 500", "horizon = 501", "exceeds scenario"),
            ("budget_steps = 10_000", "budget_steps = 0", "positive integer"),
            ('13 = "checkpoints/ippo-13.pt"', '14 = "checkpoints/ippo-13.pt"', "checkpoints"),
            ('13 = "checkpoints/ippo-13.pt"', '13 = "checkpoints/ippo-12.pt"', "distinct checkpoint"),
        ]
        with tempfile.TemporaryDirectory() as temp:
            config = self._copy_reference(Path(temp))
            for old, new, error in cases:
                with self.subTest(case=new):
                    config.write_text(reference.replace(old, new), encoding="utf-8")
                    with self.assertRaisesRegex(ProtocolError, error):
                        load_protocol(config)

    def test_run_identity_is_portable_between_checkouts_and_line_endings(self):
        source = REFERENCE.read_text(encoding="utf-8")
        original = load_protocol(REFERENCE)
        with tempfile.TemporaryDirectory() as temp:
            config = self._copy_reference(Path(temp))
            config.write_text(source, encoding="utf-8", newline="\r\n")
            copied = load_protocol(config)
            self.assertEqual(copied.config_sha256, original.config_sha256)
            self.assertEqual(
                [run.run_id for run in copied.expected_runs()],
                [run.run_id for run in original.expected_runs()],
            )

    @staticmethod
    def _copy_reference(root: Path) -> Path:
        config = root / "experiments" / REFERENCE.name
        config.parent.mkdir()
        shutil.copyfile(REFERENCE.parent.parent / "reference-trade.toml", root / "reference-trade.toml")
        return config


if __name__ == "__main__":
    unittest.main()
