import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from marl_env.experiment_evaluation import evaluate_series, replay_episode
from marl_env.experiment_jobs import WorkerSettings
from marl_env.experiment_protocol import load_protocol
from marl_env.experiment_report import build_report


_REPO = Path(__file__).resolve().parents[2]
_BRIDGE = os.environ.get("SETTLEMENT_BRIDGE")


@unittest.skipUnless(_BRIDGE, "set SETTLEMENT_BRIDGE to the compiled Rust bridge")
class PolicyEvaluationTest(unittest.TestCase):
    def test_scheduled_llm_preserves_outcomes_and_replays_without_api(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "experiment.toml"
            scenario = (_REPO / "scenarios/ippo-pilot.toml").as_posix()
            source.write_text(
                'version = 1\nhorizon = 3\n'
                '[seeds]\ntrain = [1]\nvalidation = [2]\ntest = [3]\n'
                '[training]\nbudget_steps = 8\nseeds = [11]\n'
                '[[scenarios]]\nid = "pilot"\n'
                f'path = {json.dumps(scenario)}\n'
                '[[strategies]]\nid = "custom"\nkind = "python"\n'
                'factory = "marl_env.policies:FixedRulePolicy"\n'
                '[[strategies]]\nid = "language"\nkind = "llm"\n'
                '[strategies.options]\nendpoint = "https://model.invalid/v1/chat/completions"\n'
                'model = "fixture"\nmax_calls = 3\n'
                'input_cost_per_million = 2.0\noutput_cost_per_million = 4.0\n',
                encoding="utf-8",
            )
            protocol = load_protocol(source)
            runs = protocol.expected_runs()
            bridge = Path(_BRIDGE)
            workers = WorkerSettings(("cpu",))
            actions = [{"type": "demolish", "building_id": 2**32 - 1}]
            completion = {
                "choices": [{"message": {"content": json.dumps({"actions": actions})}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20},
            }
            responses = [io.BytesIO(json.dumps(completion).encode()), io.BytesIO(b"broken"), URLError("offline")]
            with patch("marl_env.llm_policy.urlopen", side_effect=responses) as endpoint:
                status = evaluate_series(bridge, root, protocol, runs, workers, revision="fixture")
                self.assertEqual([job.status for job in status], ["completed", "completed"],
                                 [job.message for job in status])
                self.assertEqual(endpoint.call_count, 3)

            run = runs[1]
            directory = root / run.run_id
            trace = directory / "decisions.jsonl"
            records = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0]["outcomes"]["0"][0]["outcome"]["status"], "rejected")
            self.assertEqual(
                [item["status"] for record in records for item in record["policy_usage"]],
                ["ok", "invalid_response", "api_error", "budget_exhausted",
                 "budget_exhausted", "budget_exhausted"],
            )
            with (directory / "metrics.csv").open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            costs = [float(row["value"]) for row in rows if row["metric"] == "policy_cost"]
            self.assertAlmostEqual(sum(costs), 0.00024)
            report = build_report(root, protocol, [run])
            self.assertEqual(report.examples[0]["rejections"][0]["action"], actions[0])

            with patch("marl_env.llm_policy.urlopen", side_effect=AssertionError("unexpected call")):
                self.assertEqual(replay_episode(bridge, directory, protocol, run)["turns"], 3)
                skipped = evaluate_series(bridge, root, protocol, runs, workers, revision="fixture")
                self.assertEqual([job.status for job in skipped], ["skipped", "skipped"])
            with trace.open("a", encoding="utf-8") as file:
                file.write("{}\n")
            with self.assertRaisesRegex(ValueError, "decisions_sha256"):
                replay_episode(bridge, directory, protocol, run)
