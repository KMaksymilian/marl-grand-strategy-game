"""Verify the Jev provider probe, CLI episode and offline replay with Rust V3."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from ml_brain.__main__ import main
from ml_brain.backends.jev import DEFAULT_JEV_MODEL
from ml_brain.scripts import ml_brains_provider_probe


ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "scenarios/experiments/ml-brains-jev-demo.toml"
TEST_KEY = "local-jev-transport-test-key"


def _criteria(body):
    request = json.loads(body)
    if request["model"] != DEFAULT_JEV_MODEL:
        raise AssertionError("unexpected requested model")
    return request["questions"]["decision"]["criteria"]


def _answer(choice):
    return json.dumps({
        "model": DEFAULT_JEV_MODEL,
        "answers": {"decision": {"type": "choice", "choice": choice}},
        "usage": {"input_tokens": 25, "output_tokens": 4},
    }).encode()


class DemoTransport:
    """Apply a command, abstain, fail the API and submit a caravan without stock."""

    def __init__(self):
        self.decisions = iter(("clear_market_offers", "stop", "error", "order_caravan"))
        self.calls = 0

    def __call__(self, body, key, deadline):
        if key != TEST_KEY:
            raise AssertionError("the CLI did not read the environment credential")
        self.calls += 1
        choices = _criteria(body)
        if "stop" in choices:
            kind = next(self.decisions)
            if kind == "error":
                raise OSError("stub provider is unavailable")
            return _answer(kind)
        for value in ("Wood", "sell", "done"):
            if value in choices:
                return _answer(value)
            for name, description in choices.items():
                if description.strip('"') == value:
                    return _answer(name)
        # Choose the first interval or value for units and price.
        return _answer(next(iter(choices)))


class JevDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            binary = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = target / "debug" / binary
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

    def _invoke(self, *args):
        stdout = StringIO()
        with redirect_stdout(stdout):
            status = main([*map(str, args), "--bridge", str(self.bridge)])
        self.assertEqual(status, 0)
        return json.loads(stdout.getvalue())

    def test_probe_uses_opening_candidates_for_both_roles(self):
        observed = []

        def transport(body, key, deadline):
            observed.append(_criteria(body))
            return _answer("stop")

        stdout = StringIO()
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY}):
            with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=transport), redirect_stdout(stdout):
                status = ml_brains_provider_probe.main([
                    "jev", "--bridge", str(self.bridge), "--deadline-s", "10", "--command-limit", "1",
                ])
        self.assertEqual(status, 0)
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["decision_contract"], {"version": 3, "command_limit": 1})
        roles = {row["role"]: row for row in report["roles"]}
        self.assertEqual(set(roles), {"nation", "settlement"})
        self.assertEqual(len(observed), 2)
        self.assertTrue(any("enact_decree" in options for options in observed))
        self.assertTrue(any("clear_market_offers" in options for options in observed))
        for role in roles.values():
            self.assertEqual(role["status"], "ok")
            self.assertEqual(role["choice_kind"], "abstain")
            self.assertEqual(role["api_calls"], 1)
            self.assertEqual(role["input_tokens"], 25)
            self.assertEqual(role["output_tokens"], 4)
            self.assertEqual(role["model"], DEFAULT_JEV_MODEL)

    def test_cli_publishes_all_outcomes_and_replays_without_jev(self):
        transport = DemoTransport()
        with TemporaryDirectory() as directory:
            artifact = Path(directory) / "episode"
            with patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY}):
                with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=transport):
                    run = self._invoke("run", CONFIG, "--output", artifact, "--revision", "test")
            self.assertTrue(run["complete"])
            self.assertEqual(run["last_turn"], 4)
            journal = (artifact / "turns.jsonl").read_text(encoding="utf-8")
            manifest_text = (artifact / "manifest.json").read_text(encoding="utf-8")
            self.assertNotIn(TEST_KEY, journal + manifest_text)
            manifest = json.loads(manifest_text)
            self.assertEqual(manifest["scenario_seed"], 2026)
            self.assertEqual(manifest["policy_seed"], 17)
            events = [json.loads(line) for line in journal.splitlines()]
            choices = [
                choice for event in events if event["kind"] == "intent"
                for choice in event["choices"]
                if choice["role"] == "settlement" and choice["entity_id"] == 0
            ]
            self.assertEqual([choice["status"] for choice in choices],
                             ["submitted", "abstain", "backend_error", "submitted"])
            self.assertEqual(sum(choice["provider"]["api_calls"] for choice in choices), transport.calls)
            self.assertEqual(choices[0]["provider"]["model"], DEFAULT_JEV_MODEL)
            self.assertEqual(choices[0]["provider"]["input_tokens"], 25)
            self.assertGreaterEqual(choices[0]["provider"]["elapsed_s"], 0)
            outcomes = [
                action["outcome"]["status"] for event in events if event["kind"] == "result"
                for decision in event["result"]["settlement_decisions"] if decision["settlement_id"] == 0
                for action in decision["results"]
            ]
            self.assertEqual(outcomes, ["applied", "rejected"])
            with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=AssertionError) as attempted:
                replay = self._invoke("replay", artifact, "--mode", "full")
                attempted.assert_not_called()
            self.assertEqual(replay["confirmed_turns"], 4)

    def test_discrete_manifest_and_canonical_storage_replay(self):
        def storage(body, key, deadline):
            options = _criteria(body)
            if "stop" in options:
                return _answer("set_storage_order")
            return _answer(next(k for k, v in options.items() if "food_first" in v))

        with TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            artifact = Path(directory) / "episode"
            config.write_text(CONFIG.read_text(encoding="utf-8") +
                              '\n[backends.jev.space]\nversion = "discrete-v1"\n', encoding="utf-8")
            with patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY}):
                with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=storage) as sent:
                    self._invoke("run", config, "--output", artifact, "--revision", "test")
            self.assertEqual(sent.call_count, 8)
            manifest = json.loads((artifact / "manifest.json").read_text(encoding="utf-8"))
            space = manifest["backends"]["jev"]["settings"]["space"]
            self.assertEqual((space["version"], space["top_k"]), ("discrete-v1", 8))
            journal = (artifact / "turns.jsonl").read_text(encoding="utf-8")
            self.assertIn("set_storage_order", journal)
            self.assertNotIn("food_first", journal)
            with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=AssertionError):
                self.assertEqual(self._invoke("replay", artifact, "--mode", "full")["confirmed_turns"], 4)

    def test_decision_timeout_records_dispatched_api_call(self):
        release = Event()

        def transport(body, key, deadline):
            release.wait(5)
            return _answer("stop")

        with TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            artifact = Path(directory) / "episode"
            config.write_text(
                CONFIG.read_text(encoding="utf-8").replace("actor_timeout_s = 30", "actor_timeout_s = 0.5"),
                encoding="utf-8",
            )
            try:
                with patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY}):
                    with patch("ml_brain.backends.jev.JevTransport.__call__", side_effect=transport):
                        self._invoke("run", config, "--output", artifact, "--revision", "test")
            finally:
                release.set()
            events = (artifact / "turns.jsonl").read_text(encoding="utf-8").splitlines()
            opening = next(event for event in map(json.loads, events) if event["kind"] == "intent")
            choice = next(choice for choice in opening["choices"]
                          if choice["role"] == "settlement" and choice["entity_id"] == 0)
            self.assertEqual(choice["status"], "timeout")
            self.assertEqual(choice["provider"]["api_calls"], 1)
            self.assertIsNone(choice["provider"]["input_tokens"])
