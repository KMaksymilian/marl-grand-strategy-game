import tempfile
import unittest
from pathlib import Path

from marl_env.experiment_artifacts import RunArtifactWriter, RuntimeMetadata
from marl_env.experiment_protocol import load_protocol
from marl_env.experiment_report import summarize
from marl_env.metrics import SettlementMetrics, TurnMetrics


class ExperimentReportTest(unittest.TestCase):
    def test_summary_includes_zero_trade_runs_and_separates_reward(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "world.toml").write_text("turn_limit = 1\n", encoding="utf-8")
            protocol_path = root / "protocol.toml"
            protocol_path.write_text(
                'version = 1\nhorizon = 1\n'
                '[seeds]\ntrain = [1]\nvalidation = [2]\ntest = [3, 4]\n'
                '[training]\nbudget_steps = 1\nseeds = [11]\n'
                '[[scenarios]]\nid = "world"\npath = "world.toml"\n'
                '[[strategies]]\nid = "fixed-rule"\nkind = "baseline"\n',
                encoding="utf-8",
            )
            protocol = load_protocol(protocol_path)
            runs = protocol.expected_runs()
            runtime = RuntimeMetadata("test", {"python": "test"}, {"cpu": "test"})
            for run in runs:
                settlement = SettlementMetrics(
                    opening_population=100, closing_population=98, demand={},
                    consumed={}, fulfillment=0.5, fixed_basket_fulfillment=0.25,
                    shortage=True, produced={}, lost={}, trade_received={},
                    market_trade_count=int(run.seed == 3),
                    market_trade_units={"wood": 40} if run.seed == 3 else {},
                    happiness=42.0,
                )
                with RunArtifactWriter(root, protocol, run, runtime) as writer:
                    writer.append_turn(1, TurnMetrics(0.75, {1: settlement}, 2, 1))

            rows, examples = summarize(root, protocol, list(runs))
            summary = {row.metric: row for row in rows}
            self.assertEqual(summary["market_trade_units"].n, 2)
            self.assertEqual(summary["market_trade_units"].mean, 20)
            self.assertAlmostEqual(summary["market_trade_units"].sample_stddev, 800 ** 0.5)
            self.assertEqual(summary["reward"].mean, 0.75)
            self.assertEqual(summary["fixed_basket_fulfillment"].mean, 0.25)
            self.assertEqual(summary["population_change"].mean, -2)
            self.assertEqual(summary["rejection_rate"].mean, 0.5)
            self.assertEqual({row["metric"] for row in examples},
                             {"market_trade_units", "rejected_actions"})
            self.assertEqual(examples[0]["evaluation_seed"], 3)
