"""Verify both Stage II experiments with synthetic TypeSafe responses only."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ml_brain.__main__ import main
from ml_brain.backends.jev import JevBackend
from ml_brain.policies.space import PolicySpace
from ml_brain.scripts.episode_usage import summarize
from ml_brain.scripts.jev_smoke import CONFIG, select_nation
from ml_brain.tests.helpers.jev import NATION, ROOT, TEST_KEY, make_context, scripted_transport


class JevExperiments(unittest.TestCase):
    @patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY})
    def test_diplomacy_with_other_nations_available(self):
        # The single-nation map cannot supply a treaty partner.
        backend = JevBackend(space=PolicySpace(), transport=scripted_transport(["propose_treaty"]))
        self.addCleanup(backend.close)
        context = make_context("nation", {"propose_treaty": [[
            {"name": "target", "values": [2, 3]},
            {"name": "treaty", "values": ["trade_agreement", "alliance"]},
        ]]})
        result = backend.decide_candidates(NATION, context)
        self.assertEqual(result["actions"], [
            {"type": "propose_treaty", "target": 2, "treaty": "trade_agreement"},
        ])

    def invoke(self, *args, configure_run=None):
        binary = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        bridge = Path(os.environ.get("SIMULATION_BRIDGE", target / "debug" / binary))
        if not bridge.is_file():
            self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        with redirect_stdout(StringIO()) as stdout:
            self.assertEqual(main([*map(str, args), "--bridge", str(bridge)], configure_run=configure_run), 0)
        return json.loads(stdout.getvalue())

    def test_both_experiments_and_keyless_replay(self):
        for role, configure_run, commands in (
            ("settlement", None, ("clear_market_offers", "set_storage_order")),
            ("nation", select_nation, ("subsidize", "set_tax_rate")),
        ):
            with self.subTest(role=role), TemporaryDirectory() as directory:
                output = Path(directory) / "episode"
                transport = scripted_transport(
                    [*commands, "stop", "stop"], usage={"input_tokens": 25, "output_tokens": 4},
                )
                with patch.dict(os.environ, {"TYPESAFE_API_KEY": TEST_KEY}), patch(
                    "ml_brain.backends.jev.JevTransport.__call__", side_effect=transport,
                ) as sent:
                    run = self.invoke("run", CONFIG, "--output", output, "--revision", "test",
                                      configure_run=configure_run)
                self.assertTrue(run["complete"])
                self.assertEqual(run["last_turn"], 4)
                self.assertLessEqual(sent.call_count, 40)
                usage = summarize([output], input_rate=1, output_rate=2)
                self.assertEqual((usage["turns"], usage["decisions"], usage["applied"]), (4, 4, 2))
                self.assertEqual(usage["requests"], sent.call_count)
                self.assertEqual(usage["confirmed_input_tokens"], 25 * sent.call_count)
                self.assertIsNone(usage["confirmed_cached_tokens"])
                self.assertAlmostEqual(usage["estimated_usd"], 33 * sent.call_count / 1e6)
                self.assertNotIn(TEST_KEY, json.dumps(usage))
                for path in output.iterdir():
                    if path.is_file():
                        self.assertFalse(TEST_KEY.encode() in path.read_bytes(), path.name)
                manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
                execution = manifest["execution"]
                self.assertEqual(execution.get("actor_workers", 1), 1)
                self.assertEqual(execution["decision_contract"], {"version": 3, "command_limit": 1})
                settings = manifest["backends"]["jev"]["settings"]
                self.assertEqual(settings["space"], vars(PolicySpace()))
                self.assertEqual(settings["strategy"], "adaptive")
                self.assertEqual(settings["max_requests"], 10)
                lines = (output / "turns.jsonl").read_text(encoding="utf-8").splitlines()
                events = [json.loads(line) for line in lines]
                choices = [
                    choice for event in events if event["kind"] == "intent"
                    for choice in event["choices"] if choice.get("provider")
                ]
                self.assertEqual([(c["role"], c["entity_id"]) for c in choices], [(role, 0)] * 4)
                self.assertEqual([c["status"] for c in choices], ["submitted"] * 2 + ["abstain"] * 2)
                self.assertEqual(sum(c["provider"]["api_calls"] for c in choices), sent.call_count)
                outcomes = [
                    action["outcome"]["status"] for event in events if event["kind"] == "result"
                    for decision in event["result"][f"{role}_decisions"] if decision[f"{role}_id"] == 0
                    for action in decision["results"]
                ]
                self.assertEqual(outcomes, ["applied", "applied"])
                with patch.dict(os.environ), patch("ml_brain.backends.jev.JevTransport.__call__") as attempted:
                    os.environ.pop("TYPESAFE_API_KEY", None)
                    replay = self.invoke("replay", output)
                    attempted.assert_not_called()
                self.assertEqual(replay["confirmed_turns"], 4)
