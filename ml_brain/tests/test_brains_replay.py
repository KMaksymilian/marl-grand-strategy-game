"""Exercise durable episode artifacts and replay on fresh Rust processes."""

import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.connection.environment import _decode_step
from ml_brain.evaluation.journal import EpisodeJournal, _scenario_inputs
from ml_brain.evaluation.replay import EpisodeReplay, ReplayMismatch


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"
SEED = 2026


class StaticEvaluator:
    def evaluate(self, intent, result):
        """Return fixture metric rows with zero and missing values to exercise CSV serialization."""
        return [
            {
                "turn": result.state.turn, "scope": "settlement", "actor_id": 0,
                "metric": "submitted_actions", "material": None, "value": 0,
            },
            {
                "turn": result.state.turn, "scope": "scenario", "actor_id": None,
                "metric": "needs", "material": None, "value": None,
            },
        ]


class MarketAgent:
    def decide(self, observation, context):
        """Return the fixed market action for journal and replay tests."""
        return {"kind": "actions", "actions": [{"type": "clear_market_offers"}]}


def records(directory):
    """Load the recorded JSONL events from the episode artifact."""
    return [json.loads(line) for line in (directory / "turns.jsonl").read_text(encoding="utf-8").splitlines()]


class ScenarioInputsTest(unittest.TestCase):
    def test_hashes_settlement_start_profile_from_the_rules_directory(self):
        """Record the digest of the selected profile alongside the existing rule files."""
        with tempfile.TemporaryDirectory() as temporary:
            scenario = Path(temporary) / "scenario.toml"
            scenario.write_text(
                f"rules_directory = {json.dumps(ROOT.as_posix())}\n"
                'settlement_start = "settlement_start.toml"\n',
                encoding="utf-8",
            )
            _, inputs = _scenario_inputs(scenario)
        profile = (ROOT / "settlement_start.toml").read_bytes()
        self.assertEqual(inputs["rules_sha256"]["settlement_start.toml"], hashlib.sha256(profile).hexdigest())


class EpisodeReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Find and validate the Rust bridge used by the replay tests."""
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = (target / "debug" / executable).resolve()
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

    def setUp(self):
        """Create the scenario, episode destination and journal in an isolated test directory."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.destination = self.directory / "episode"
        self.scenario = self.directory / "scenario.toml"
        self.source = SCENARIO.read_text(encoding="utf-8").replace(
            'rules_directory = ".."', f"rules_directory = {json.dumps(ROOT.as_posix())}",
        )
        self.scenario.write_text(self.source, encoding="utf-8")
        self.assignments = AssignmentPolicy(settlement={1: "market"})
        self.journal = EpisodeJournal(
            self.destination,
            binary_path=self.bridge,
            scenario_path=self.scenario,
            revision="test",
            scenario_seed=SEED,
            policy_seed=17,
            assignments=self.assignments,
        )

    def orchestrator(self, environment):
        """Connect the supplied environment to the fixture assignments, policies, journal and evaluator."""
        return EpisodeOrchestrator(
            environment, self.assignments, nation_agents={}, settlement_agents={"market": MarketAgent()},
            policy_seed=17, journal=self.journal, evaluator=StaticEvaluator(),
        )

    def run_episode(self):
        """Run the fixture episode through the real bridge and return its summary."""
        with DualRoleEnvironment(self.bridge, self.scenario) as environment:
            return self.orchestrator(environment).run_episode(SEED)

    def test_replays_with_multi_digit_settlement_ids(self):
        source = (ROOT / "scenarios" / "continental-training.toml").read_text(encoding="utf-8")
        self.scenario.write_text(
            source.replace('rules_directory = ".."', f"rules_directory = {json.dumps(ROOT.as_posix())}")
            .replace("turn_limit = 100", "turn_limit = 1"),
            encoding="utf-8",
        )
        self.journal = EpisodeJournal(
            self.destination,
            binary_path=self.bridge,
            scenario_path=self.scenario,
            revision="test",
            scenario_seed=SEED,
            policy_seed=17,
            assignments=self.assignments,
        )
        self.assertTrue(self.run_episode().completed)
        replay = EpisodeReplay(self.destination, binary_path=self.bridge).run()
        self.assertEqual(replay.confirmed_turns, 1)

    def test_journal_rejects_mismatched_live_provenance_before_reset(self):
        """Verify that provenance mismatches are rejected before reset or artifact publication."""
        with DualRoleEnvironment(self.bridge, self.scenario) as environment:
            with patch.object(environment, "reset", wraps=environment.reset) as reset:
                with self.assertRaisesRegex(ValueError, "reset seed"):
                    self.orchestrator(environment).run_episode(SEED + 1)
                for assignments, policy_seed, field in (
                    (self.assignments, 18, "policy seed"),
                    (AssignmentPolicy(), 17, "assignments"),
                ):
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                        EpisodeOrchestrator(
                            environment, assignments, nation_agents={},
                            settlement_agents={"market": MarketAgent()},
                            policy_seed=policy_seed, journal=self.journal,
                        ).run_episode(SEED)
                reset.assert_not_called()
        with DualRoleEnvironment(self.bridge, SCENARIO) as environment:
            with self.assertRaisesRegex(ValueError, "binary or scenario"):
                self.orchestrator(environment).run_episode(SEED)
        self.assertFalse(self.destination.exists())

    def test_intent_is_durable_before_submit_and_result_follows_validation(self):
        """Verify that intent is durable before dispatch and results are written only after validation."""
        trace = []
        sync_count = 0

        def sync(fd):
            """Run the original filesystem sync and count completed calls."""
            nonlocal sync_count
            os_fsync(fd)
            sync_count += 1

        def decode(*args):
            """Assert that only reset and intent are durable when the step response is validated."""
            trace.append("validated")
            self.assertEqual([row["kind"] for row in records(self.journal.artifact_path)], ["reset", "intent"])
            return _decode_step(*args)

        os_fsync = os.fsync
        with DualRoleEnvironment(self.bridge, self.scenario) as environment:
            exchange = environment._exchange
            append_intent = self.journal.append_intent
            append_result = self.journal.append_result

            def write_intent(intent):
                """Append the turn intent and verify that it reaches durable storage."""
                before = sync_count
                append_intent(intent)
                self.assertGreater(sync_count, before)
                trace.append("intent synced")

            def send(payload):
                """Verify that the saved intent matches the submitted bytes before forwarding the step."""
                if json.loads(payload)["op"] == "step":
                    self.assertFalse(self.destination.exists())
                    reset, intent = records(self.journal.artifact_path)
                    self.assertEqual(reset["turn"], 0)
                    self.assertEqual(base64.b64decode(intent["request_b64"]), payload)
                    trace.append("submitted")
                return exchange(payload)

            def write_result(result):
                """Append the validated result and verify that it reaches durable storage before publication."""
                before = sync_count
                self.assertFalse(self.destination.exists())
                append_result(result)
                self.assertGreater(sync_count, before)
                trace.append("result synced")

            with (
                patch("ml_brain.evaluation.journal.os.fsync", side_effect=sync),
                patch("ml_brain.connection.environment._decode_step", side_effect=decode),
                patch.object(environment, "_exchange", side_effect=send),
                patch.object(self.journal, "append_intent", side_effect=write_intent),
                patch.object(self.journal, "append_result", side_effect=write_result),
            ):
                summary = self.orchestrator(environment).run_episode(SEED)

        self.assertEqual(trace, ["intent synced", "submitted", "validated", "result synced"])
        self.assertTrue(summary.completed)
        self.assertEqual(self.journal.artifact_path, self.destination)
        with (self.destination / "metrics.csv").open(newline="", encoding="utf-8") as stream:
            self.assertEqual(list(csv.reader(stream)), [
                ["turn", "scope", "actor_id", "metric", "material", "value"],
                ["1", "settlement", "0", "submitted_actions", "", "0"],
                ["1", "scenario", "", "needs", "", ""],
            ])
        manifest = json.loads((self.destination / "manifest.json").read_bytes())
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["assignments"]["settlement"], {"1": "market"})
        self.assertEqual(len(manifest["rules_sha256"]), 8)
        self.assertEqual(set(manifest["checksums"]), {"turns.jsonl", "metrics.csv"})

        with patch.object(MarketAgent, "decide", side_effect=AssertionError("replay invoked an agent")) as decide:
            report = EpisodeReplay(self.destination, binary_path=self.bridge).run()
        decide.assert_not_called()
        self.assertTrue(report.completed)
        self.assertEqual(report.confirmed_turns, 1)
        self.assertEqual(report.last_confirmed_turn, 1)
        self.assertIsNone(report.pending_turn)

    def test_lost_reply_after_rust_runs_second_step_replays_only_the_confirmed_prefix(self):
        """Verify that replay uses only the confirmed prefix when Rust runs the second step but the reply is lost."""
        self.scenario.write_text(self.source.replace("turn_limit = 1", "turn_limit = 2"), encoding="utf-8")
        self.journal = EpisodeJournal(
            self.destination, binary_path=self.bridge, scenario_path=self.scenario,
            revision="test", scenario_seed=SEED, policy_seed=17, assignments=self.assignments,
        )
        with DualRoleEnvironment(self.bridge, self.scenario) as environment:
            exchange = environment._exchange
            dispatched = []

            def lose_second_reply(payload):
                """Discard the second step response after verifying that Rust reached its closing turn."""
                response = exchange(payload)
                command = json.loads(payload)
                if command["op"] == "step":
                    dispatched.append(command["request"]["turn"])
                    if command["request"]["turn"] == 1:
                        self.assertEqual(response["result"]["state"]["turn"], 2)
                        raise EOFError("test dropped the reply after Rust accepted the request")
                return response

            with patch.object(environment, "_exchange", side_effect=lose_second_reply):
                summary = self.orchestrator(environment).run_episode(SEED)
        self.assertEqual(dispatched, [0, 1])
        self.assertFalse(summary.completed)
        self.assertEqual(summary.failure.status, "step_unknown")
        self.assertFalse(self.destination.exists())
        artifact = self.journal.artifact_path
        self.assertEqual(
            [row["kind"] for row in records(artifact)], ["reset", "intent", "result", "intent", "failure"],
        )
        replay = EpisodeReplay(artifact, binary_path=self.bridge)
        with self.assertRaisesRegex(ReplayMismatch, "published episode"):
            replay.run()
        original_step = DualRoleEnvironment.step_serialized
        with patch.object(DualRoleEnvironment, "step_serialized", autospec=True, side_effect=original_step) as step:
            report = replay.run(mode="confirmed-prefix")
        step.assert_called_once()
        self.assertEqual(json.loads(step.call_args.args[1])["request"]["turn"], 0)
        self.assertFalse(report.completed)
        self.assertEqual(report.last_confirmed_turn, 1)
        self.assertEqual(report.pending_turn, 1)
        self.assertEqual(report.failure, {"status": "step_unknown", "turn": 1, "code": None})

    def test_torn_result_without_failure_record_is_not_confirmed(self):
        """Verify that a torn result without a failure record cannot confirm a turn."""
        with DualRoleEnvironment(self.bridge, self.scenario) as environment:
            exchange = environment._exchange

            def die_after_submit(payload):
                """Simulate a bridge failure after the step request is submitted."""
                response = exchange(payload)
                if json.loads(payload)["op"] == "step":
                    self.assertTrue(response["ok"])
                    raise KeyboardInterrupt
                return response

            with patch.object(environment, "_exchange", side_effect=die_after_submit):
                with self.assertRaises(KeyboardInterrupt):
                    self.orchestrator(environment).run_episode(SEED)
        artifact = self.journal.artifact_path
        with (artifact / "turns.jsonl").open("ab") as stream:
            stream.write(b'{"kind":"result","turn":')
        report = EpisodeReplay(artifact, binary_path=self.bridge).run(mode="confirmed-prefix")
        self.assertEqual(report.confirmed_turns, 0)
        self.assertEqual(report.pending_turn, 0)
        self.assertIsNone(report.failure)

    def test_checks_scenario_and_journal_version_before_starting_rust(self):
        """Verify that scenario and journal versions are checked before the bridge starts."""
        self.assertTrue(self.run_episode().completed)
        replay = EpisodeReplay(self.destination, binary_path=self.bridge)
        self.scenario.write_text(self.source + "\n# changed\n", encoding="utf-8")
        with self.assertRaisesRegex(ReplayMismatch, r"manifest\.scenario_sha256"):
            replay.run()
        self.scenario.write_text(self.source, encoding="utf-8")
        manifest_path = self.destination / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["journal_version"] = 3
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ReplayMismatch, r"manifest\.journal_version"):
            replay.run()

    def test_checks_requested_bytes_by_turn(self):
        """Verify that replay checks the serialized request bytes for each turn."""
        self.assertTrue(self.run_episode().completed)
        rows = records(self.destination)
        intent = rows[1]
        request = json.loads(base64.b64decode(intent["request_b64"]))
        request["request"]["settlement_decisions"] = []
        intent["request_b64"] = base64.b64encode((json.dumps(request) + "\n").encode()).decode()
        path = self.destination / "turns.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        with self.assertRaisesRegex(ReplayMismatch, r"turn 0\.request_sha256"):
            EpisodeReplay(self.destination, binary_path=self.bridge).run()

    def test_reports_first_divergent_result_field(self):
        """Verify that replay reports the first field where a confirmed response diverges."""
        self.assertTrue(self.run_episode().completed)
        rows = records(self.destination)
        result = rows[-1]
        result["result"]["state"]["settlement_observations"]["0"]["gold"] += 1
        data = json.dumps(result["result"], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        result["result_sha256"] = hashlib.sha256(data).hexdigest()
        path = self.destination / "turns.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        with self.assertRaisesRegex(ReplayMismatch, r"turn 1\.result\.state\.settlement_observations\.0\.gold"):
            EpisodeReplay(self.destination, binary_path=self.bridge).run()

    def test_detects_metrics_checksum_change(self):
        """Verify that replay detects changes to the metrics checksum."""
        self.assertTrue(self.run_episode().completed)
        with (self.destination / "metrics.csv").open("ab") as stream:
            stream.write(b"\n")
        with self.assertRaisesRegex(ReplayMismatch, r"manifest\.checksums\.metrics\.csv"):
            EpisodeReplay(self.destination, binary_path=self.bridge).run()
