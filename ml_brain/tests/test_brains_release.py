"""Exercise the published CLI with real Rust and unavailable model dependencies."""

from contextlib import redirect_stderr, redirect_stdout
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from ml_brain import BackendIdentity, ModelReply
from ml_brain import __main__ as cli


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios/ml-brains-smoke.toml"
MULTI_TURN_SCENARIO = ROOT / "scenarios/ml-brains-evaluation.toml"
DEADLINES = """
actor_timeout_s = 5
turn_decision_timeout_s = 10
bridge_timeout_s = 5
"""
REFERENCE_AGENTS = """
[agents.nation_ref]
kind = "reference_nation"

[agents.settlement_ref]
kind = "reference_settlement"

[assignment.nation]
"0" = "nation_ref"

[assignment.defaults]
settlement = "settlement_ref"
"""
BLOCK_MODEL_IMPORTS = """
import sys
from importlib.abc import MetaPathFinder


class UnavailableModels(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        '''Simulate missing optional model libraries in the CLI subprocess.'''
        if fullname.partition(".")[0] in {"accelerate", "huggingface_hub", "openai", "torch", "transformers"}:
            raise ModuleNotFoundError(f"release test disabled {fullname}", name=fullname)


sys.meta_path.insert(0, UnavailableModels())
"""
DROP_ALTERNATIVE_REPLY = """
import json
import runpy

from ml_brain import DualRoleEnvironment


exchange = DualRoleEnvironment._exchange
second_turn_replies = 0


def lose_alternative_reply(self, payload):
    '''Discard the alternative episode reply after Rust executes the second turn.'''
    global second_turn_replies
    reply = exchange(self, payload)
    command = json.loads(payload)
    if command["op"] == "step" and command["request"]["turn"] == 1:
        second_turn_replies += 1
        if second_turn_replies == 2:
            assert reply["result"]["state"]["turn"] == 2
            raise EOFError("test dropped the alternative reply after Rust executed the step")
    return reply


DualRoleEnvironment._exchange = lose_alternative_reply
runpy.run_module("ml_brain", run_name="__main__", alter_sys=True)
"""


class BrainsReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Find and validate the Rust bridge for the CLI integration tests."""
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = (target / "debug" / executable).resolve()
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        cls.binary_sha256 = sha256(cls.bridge.read_bytes()).hexdigest()

    def setUp(self):
        """Create an isolated workspace for CLI fixtures and artifacts."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        (self.directory / "sitecustomize.py").write_text(BLOCK_MODEL_IMPORTS, encoding="utf-8")
        self.environ = os.environ.copy()
        self.environ.pop("OPENAI_API_KEY", None)
        self.environ["PYTHONPATH"] = str(self.directory)

    def cli(self, *args, expected=0, script=None):
        """Run the CLI or its wrapper script and check the process exit status."""
        entry = ["-m", "ml_brain"] if script is None else ["-c", script]
        result = subprocess.run(
            [sys.executable, *entry, *map(str, args)], cwd=ROOT, env=self.environ,
            capture_output=True, encoding="utf-8", timeout=60, check=False,
        )
        self.assertEqual(result.returncode, expected, f"{result.stdout}\n{result.stderr}")
        return result

    def config(self, text):
        """Write the supplied TOML configuration to the test workspace."""
        path = self.directory / "release.toml"
        path.write_text(text, encoding="utf-8")
        return path

    def matrix(self, scenario, horizon):
        """Build a paired CLI evaluation configuration with the supplied scenario and horizon."""
        return self.config(f"""
version = 1
policy_seed = 17
baseline_id = "reference"
{DEADLINES}
[seeds]
validation = [2026]
test = [2027, 2028]

[[scenarios]]
id = "smoke"
path = {json.dumps(scenario.as_posix())}
expected_turn_limit = {horizon}

[alternative]
id = "idle-nation"
role = "nation"
actor_id = 0
agent = "nation_idle"

[agents.nation_idle]
kind = "abstain"
role = "nation"

[[metrics]]
scope = "nation"
actor_id = 0
metric = "subsidy_gold"

{REFERENCE_AGENTS}
""")

    def read_report(self, path):
        """Read a published JSON report from disk."""
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_published(self, artifact, *, seed=2026, horizon=1):
        """Verify that a published artifact contains the expected manifest, journal and checksum metadata."""
        self.assertEqual(
            {path.name for path in artifact.iterdir()},
            {"manifest.json", "turns.jsonl", "metrics.csv"},
        )
        manifest = self.read_report(artifact / "manifest.json")
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["binary_sha256"], self.binary_sha256)
        self.assertEqual(manifest["revision"], "release-test")
        self.assertEqual(manifest["scenario_seed"], seed)
        self.assertEqual(manifest["policy_seed"], 17)
        self.assertEqual(manifest["horizon"], horizon)
        for name in ("turns.jsonl", "metrics.csv"):
            self.assertEqual(manifest["checksums"][name], sha256((artifact / name).read_bytes()).hexdigest())
        with (artifact / "metrics.csv").open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual({int(row["turn"]) for row in rows}, set(range(1, horizon + 1)))

    def replay(self, artifact, mode="full", *, expected=0):
        """Run the replay subcommand with the requested mode and exit status."""
        return self.cli("replay", artifact, "--bridge", self.bridge, "--mode", mode, expected=expected)

    def test_run_publishes_one_reference_episode(self):
        """Verify that the reference run publishes a single complete episode."""
        config = self.config(f"""
version = 1
scenario = {json.dumps(SCENARIO.as_posix())}
scenario_seed = 2027
policy_seed = 17
expected_turn_limit = 1
{DEADLINES}
{REFERENCE_AGENTS}
""")
        artifact = self.directory / "run"
        self.cli("run", config, "--bridge", self.bridge, "--output", artifact, "--revision", "release-test")
        self.assert_published(artifact, seed=2027)

    def test_compare_publishes_both_references_and_replays_without_models(self):
        """Verify that the paired reference run publishes both arms and supports model-free replay."""
        output = self.directory / "comparison"
        self.cli(
            "compare", self.matrix(SCENARIO, 1), "--split", "validation",
            "--bridge", self.bridge, "--output", output, "--revision", "release-test",
        )
        report = self.read_report(output / "comparison.json")
        self.assertEqual(report["split"], "validation")
        self.assertEqual((report["expected_pairs"], report["complete_pairs"], report["excluded_pairs"]), (1, 1, 0))

        (pair,) = report["pairs"]
        self.assertEqual(pair["scenario_seed"], 2026)
        (metric,) = pair["metrics"]
        self.assertEqual((metric["baseline"], metric["alternative"], metric["delta"]), (3, 0, 3))
        self.assertEqual([run["variant"] for run in pair["runs"]], ["reference", "idle-nation"])
        for run in pair["runs"]:
            with self.subTest(variant=run["variant"]):
                artifact = output / "smoke" / "2026" / run["variant"]
                self.assertEqual(Path(run["artifact_path"]), artifact)
                self.assertIsNone(run["reason"])
                self.assert_published(artifact)
                replay = json.loads(self.replay(artifact).stdout)
                self.assertEqual(replay, {
                    "mode": "full", "completed": True, "confirmed_turns": 1,
                    "last_confirmed_turn": 1, "pending_turn": None, "failure": None,
                })

    def test_selected_model_backend_serves_both_roles_and_records_configuration(self):
        """Verify that the selected backend serves both roles and its configuration is recorded in the manifest."""
        config = self.config(f"""
version = 1
scenario = {json.dumps(SCENARIO.as_posix())}
scenario_seed = 2026
policy_seed = 17
expected_turn_limit = 1
variant = "selected"
{DEADLINES}
[backends.selected]
kind = "falcon"

[backends.unused]
kind = "openai"
model = "unused-model"

[agents.nation_model]
kind = "model"
role = "nation"
backend = "selected"

[agents.settlement_model]
kind = "model"
role = "settlement"
backend = "selected"

[assignment.nation]
"0" = "nation_model"

[assignment.settlement]
"0" = "settlement_model"
""")
        artifact = self.directory / "model"
        backend = Mock()
        backend.generate.return_value = ModelReply('{"kind":"abstain"}', input_tokens=2, output_tokens=3)
        backend.identity.return_value = BackendIdentity("fixture", "fixture-model")
        with patch.object(cli, "_build_backend", return_value=backend) as build, redirect_stdout(StringIO()):
            status = cli.main([
                "run", str(config), "--bridge", str(self.bridge), "--output", str(artifact),
                "--revision", "release-test",
            ])
        self.assertEqual(status, 0)
        build.assert_called_once_with({"kind": "falcon"})
        self.assertEqual([call.args[0].role for call in backend.generate.call_args_list], ["nation", "settlement"])
        backend.close.assert_called_once()
        self.assert_published(artifact)
        manifest = self.read_report(artifact / "manifest.json")
        self.assertEqual(manifest["execution"], {
            "variant": "selected", "actor_timeout_s": 5, "turn_decision_timeout_s": 10, "bridge_timeout_s": 5,
            "agents": {
                "nation_model": {"kind": "model", "role": "nation", "backend": "selected"},
                "settlement_model": {"kind": "model", "role": "settlement", "backend": "selected"},
            },
        })
        self.assertEqual(manifest["backends"]["selected"]["model"], "fixture-model")

    def test_compare_checks_alternative_backend_before_starting_any_episode(self):
        """Verify that comparison validates the alternative backend before starting either episode."""
        config = self.matrix(SCENARIO, 1)
        text = config.read_text(encoding="utf-8").replace(
            'kind = "abstain"\nrole = "nation"',
            'kind = "model"\nrole = "nation"\nbackend = "unavailable"',
        )
        config.write_text(text + '\n[backends.unavailable]\nkind = "openai"\nmodel = "fixture"\n', encoding="utf-8")
        output = self.directory / "bad-alternative-backend"
        with (
            patch.object(cli, "_build_backend", side_effect=ValueError("test backend unavailable")),
            patch.object(cli, "_episode") as episode,
            redirect_stderr(StringIO()) as stderr,
        ):
            status = cli.main([
                "compare", str(config), "--bridge", str(self.bridge), "--output", str(output),
                "--split", "validation", "--revision", "release-test",
            ])
        self.assertEqual(status, 2)
        self.assertIn("test backend unavailable", stderr.getvalue())
        episode.assert_not_called()
        self.assertFalse(output.exists())

    def test_lost_reply_keeps_only_the_confirmed_prefix_and_excludes_pair(self):
        """Verify that a lost reply preserves the confirmed prefix and excludes the interrupted pair."""
        output = self.directory / "interrupted"
        self.cli(
            "compare", self.matrix(MULTI_TURN_SCENARIO, 6), "--split", "validation",
            "--bridge", self.bridge, "--output", output, "--revision", "release-test",
            script=DROP_ALTERNATIVE_REPLY, expected=1,
        )
        report = self.read_report(output / "comparison.json")
        self.assertEqual((report["expected_pairs"], report["complete_pairs"], report["excluded_pairs"]), (1, 0, 1))
        (pair,) = report["pairs"]
        self.assertEqual(pair["metrics"], [])
        baseline, interrupted = pair["runs"]
        self.assert_published(Path(baseline["artifact_path"]), horizon=6)
        self.assertFalse(interrupted["complete"])
        self.assertEqual(interrupted["last_turn"], 1)
        self.assertEqual(interrupted["reason"], "step_unknown")
        self.assertFalse((output / "smoke" / "2026" / "idle-nation").exists())

        staging = Path(interrupted["artifact_path"])
        self.assertTrue(staging.name.startswith(".staging-"))
        self.assertEqual(self.read_report(staging / "manifest.json")["status"], "incomplete")
        self.assertIn("published episode", self.replay(staging, expected=2).stderr)
        replay = json.loads(self.replay(staging, "confirmed-prefix").stdout)
        self.assertEqual(replay, {
            "mode": "confirmed-prefix", "completed": False, "confirmed_turns": 1,
            "last_confirmed_turn": 1, "pending_turn": 1,
            "failure": {"status": "step_unknown", "turn": 1, "code": None},
        })


if __name__ == "__main__":
    unittest.main()
