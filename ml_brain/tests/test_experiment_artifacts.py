import csv
import json
import tempfile
import unittest
from pathlib import Path

from marl_env.experiment_artifacts import (
    RunArtifactWriter,
    RuntimeMetadata,
    validate_artifacts,
)
from marl_env.experiment_protocol import load_protocol
from marl_env.metrics import SettlementMetrics, TurnMetrics


_CONFIG = """
version = 1
horizon = 2
[seeds]
train = [1]
validation = [2]
test = [3, 4]
[training]
budget_steps = 100
seeds = [10]
[[scenarios]]
id = "test-world"
path = "scenario.toml"
[[strategies]]
id = "example"
kind = "baseline"
"""
_RUNTIME = RuntimeMetadata("example-sha", {"python": "3.13"}, {"cpu": "test-cpu"})


class ExperimentArtifactsTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "scenario.toml").write_text("turn_limit = 10\n", encoding="utf-8")
        self.config = self.root / "protocol.toml"
        self.config.write_text(_CONFIG, encoding="utf-8")
        self.protocol = load_protocol(self.config)
        self.output = self.root / "out"
        self.run_spec = self.protocol.expected_runs()[0]
        self.destination = self.output / self.run_spec.run_id
        self.metrics = TurnMetrics(0.5, {
            1: SettlementMetrics(
                opening_population=100,
                closing_population=99,
                demand={"Grain": 30, "Wood": 30},
                consumed={"Grain": 30},
                fulfillment=0.5,
                fixed_basket_fulfillment=0.5,
                shortage=True,
                produced={"Grain": 10, "Wood": 20},
                lost={"Wood": 1},
                trade_received={},
                market_trade_count=0,
                market_trade_units={},
                happiness=20.0,
            ),
        }, 4, 1)

    def _write_first_run(self):
        with RunArtifactWriter(self.output, self.protocol, self.run_spec, _RUNTIME) as writer:
            writer.append_turn(1, self.metrics)
            self.assertFalse(self.destination.exists())
            writer.append_turn(2, self.metrics)

    def test_completed_run_is_valid_and_preserves_material_units(self):
        self._write_first_run()
        self.assertEqual(validate_artifacts(self.output, self.protocol, [self.run_spec]), [])
        self.assertEqual(len(validate_artifacts(self.output, self.protocol)), 1)
        self.assertIn("missing run", validate_artifacts(self.output, self.protocol)[0])
        with (self.destination / "metrics.csv").open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        amounts = {
            row["material"]: row["value"]
            for row in rows
            if row["turn"] == "1" and row["metric"] == "produced"
        }
        self.assertEqual(amounts, {"Grain": "10", "Wood": "20"})
        with self.assertRaises(FileExistsError):
            self._write_first_run()

    def test_incomplete_or_failed_run_is_not_published(self):
        with self.assertRaisesRegex(ValueError, "recorded 1 of 2"):
            with RunArtifactWriter(self.output, self.protocol, self.run_spec, _RUNTIME) as writer:
                writer.append_turn(1, self.metrics)
        self.assertEqual(list(self.output.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "append turns in order"):
            with RunArtifactWriter(self.output, self.protocol, self.run_spec, _RUNTIME) as writer:
                writer.append_turn(2, self.metrics)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_validation_reports_mismatches_and_incomplete_artifacts(self):
        self._write_first_run()
        metadata_path = self.destination / "metadata.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["config_sha256"] = "unrelated"
        metadata["seed"] = False
        metadata.pop("dependencies")
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        (self.root / "scenario.toml").write_text("turn_limit = 11\n", encoding="utf-8")
        (self.destination / "metrics.csv").write_text("turn,broken\n", encoding="utf-8")
        errors = "\n".join(validate_artifacts(self.output, self.protocol, [self.run_spec]))
        for expected in (
            "config_sha256", "scenario_sha256", "seed", "dependencies", "metrics_sha256", "CSV header",
        ):
            self.assertIn(expected, errors)

    def test_checkpoint_identity_is_relative_and_content_addressed(self):
        checkpoint = self.root / "model.bin"
        checkpoint.write_bytes(b"example model")
        self.config.write_text(
            _CONFIG.replace('kind = "baseline"', 'kind = "checkpoint"\ncheckpoints = { 10 = "model.bin" }'),
            encoding="utf-8",
        )
        self.protocol = load_protocol(self.config)
        self.run_spec = self.protocol.expected_runs()[0]
        self.destination = self.output / self.run_spec.run_id
        self._write_first_run()
        metadata = json.loads((self.destination / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["checkpoint"], "model.bin")
        self.assertEqual(metadata["training_seed"], 10)
        self.assertEqual(len(metadata["checkpoint_sha256"]), 64)
        checkpoint.unlink()
        self.assertEqual(validate_artifacts(self.output, self.protocol, [self.run_spec]), [])
