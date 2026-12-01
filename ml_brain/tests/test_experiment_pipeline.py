import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


_REPO = Path(__file__).resolve().parents[2]
_BRIDGE = os.environ.get("SETTLEMENT_BRIDGE")


@unittest.skipUnless(_BRIDGE, "set SETTLEMENT_BRIDGE to the compiled Rust bridge")
class ExperimentPipelineTest(unittest.TestCase):
    def test_train_resume_and_cpu_evaluation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenario = (_REPO / "scenarios/ippo-pilot.toml").as_posix()
            protocol = root / "experiment.toml"
            protocol.write_text(
                'version = 1\nhorizon = 2\n'
                '[seeds]\ntrain = [1, 2]\nvalidation = [3]\ntest = [4, 5]\n'
                '[training]\nbudget_steps = 8\nseeds = [11]\n'
                '[[scenarios]]\nid = "pilot"\n'
                f'path = {json.dumps(scenario)}\n'
                '[[strategies]]\nid = "fixed-rule"\nkind = "baseline"\n'
                '[[strategies]]\nid = "shortage-aware"\nkind = "baseline"\n'
                '[[strategies]]\nid = "ippo"\nkind = "checkpoint"\ncheckpoints = { 11 = "ippo.pt" }\n'
                '[[strategies]]\nid = "mappo"\nkind = "checkpoint"\ncheckpoints = { 11 = "mappo.pt" }\n',
                encoding="utf-8",
            )
            command = [sys.executable, "-m", "marl_env.experiment", "--protocol", str(protocol)]
            bridge = str(Path(_BRIDGE).resolve())
            output = root / "evaluation"

            def invoke(*args):
                result = subprocess.run(
                    [*command, *args], capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")
                return result.stdout

            train = (
                "train", "--bridge", bridge, "--output", str(root), "--device", "cpu",
                "--environments", "2", "--rollout-steps", "2", "--revision", "pipeline-test",
            )
            self.assertEqual([x["status"] for x in json.loads(invoke(*train))],
                             ["completed", "completed"])
            self.assertEqual([x["status"] for x in json.loads(invoke(*train))],
                             ["skipped", "skipped"])
            evaluate = (
                "evaluate", "--bridge", bridge, "--output", str(output), "--device", "cpu",
                "--workers-per-device", "2", "--revision", "pipeline-test",
            )
            self.assertEqual([x["status"] for x in json.loads(invoke(*evaluate))],
                             ["completed"] * 8)
            self.assertIn("Validated 8 evaluation runs", invoke("validate", str(output)))
