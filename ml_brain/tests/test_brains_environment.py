import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic
import unittest
from unittest.mock import patch

from ml_brain.contracts import NationDecision, SettlementDecision, TurnRequest
from ml_brain.environment import (
    BridgeError,
    DualRoleEnvironment,
    StepOutcomeUnknown,
    StepRejected,
    serialize_step_request,
)

FIXTURE = Path(__file__).parent / "fixtures" / "brains" / "turn_contract.json"
PROCESS = r"""
import json
from pathlib import Path
import sys
import time

fixture, mode, trace = sys.argv[1:]
reset, stale, step = json.loads(Path(fixture).read_text(encoding="utf-8"))
reader = sys.stdin.buffer
writer = sys.stdout.buffer

def send(message):
    '''Send and flush one JSONL reply to the parent process.'''
    writer.write(json.dumps(message).encode("utf-8") + b"\n")
    writer.flush()

def read_and_record():
    '''Read one request and append its original bytes to the trace.'''
    line = reader.readline()
    with Path(trace).open("ab") as log:
        log.write(line)

reader.readline()
if mode == "commute_multiplier":
    tiles = reset["response"]["result"]["settlement_observations"]["0"]["territory"]
    tiles[0]["commute_multiplier"] = 0.0
    tiles[1]["commute_multiplier"] = 0.75
    tiles[2].pop("commute_multiplier", None)
send(reset["response"])
if mode == "blocked_write":
    time.sleep(60)
    sys.exit()

read_and_record()
if mode == "timeout":
    time.sleep(60)
    sys.exit()
if mode == "eof":
    sys.exit()
if mode == "invalid_json":
    writer.write(b"{oops}\n")
    sys.exit()
if mode == "stale":
    send(stale["response"])
    read_and_record()
if mode == "error_turn":
    stale["response"]["error"]["turn"] = 1
    send(stale["response"])
    sys.exit()
reply = step["response"]
if mode == "wrong_turn":
    reply["result"]["state"]["turn"] = 3
if mode == "versioned_state":
    reply["result"]["state"]["version"] = 2
if mode == "wrong_index":
    reply["result"]["settlement_decisions"][0]["results"][0]["index"] = 1
if mode == "wrong_kind":
    reply["result"]["settlement_decisions"][0]["results"][0]["kind"] = "hire"
if mode == "wrong_actor":
    reply["result"]["settlement_decisions"][0]["settlement_id"] = 1
if mode == "wrong_lifecycle":
    reply["result"]["lifecycle"]["extinct_nation_ids"] = [0]
send(reply)
"""


def _request() -> TurnRequest:
    """Build the recorded turn request with typed decisions for both roles."""
    batch = json.loads(FIXTURE.read_text(encoding="utf-8"))[-1]["request"]["request"]
    return TurnRequest(
        batch["turn"],
        [NationDecision(**row) for row in batch["nation_decisions"]],
        [SettlementDecision(**row) for row in batch["settlement_decisions"]],
    )


class DualRoleEnvironmentTest(unittest.TestCase):
    def setUp(self):
        """Allocate a temporary trace file and reset the tracked process."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.trace = Path(directory.name) / "requests"
        self.process = None

    def _environment(self, mode, timeout_s=2):
        """Create an environment backed by a fixture subprocess that simulates the requested bridge behavior."""
        popen = subprocess.Popen

        def launch(_argv, **kwargs):
            """Launch the fixture subprocess using the environment's original stream options."""
            self.process = popen(
                [sys.executable, "-u", "-c", PROCESS, str(FIXTURE), mode, str(self.trace)],
                **kwargs,
            )
            return self.process

        with patch("ml_brain.environment.subprocess.Popen", side_effect=launch):
            environment = DualRoleEnvironment(sys.executable, FIXTURE, timeout_s=timeout_s)
        self.addCleanup(environment.close)
        return environment

    def test_decodes_rust_samples_and_keeps_role_ids_distinct(self):
        """Verify that a bridge fixture decodes into separate nation and settlement views even when IDs overlap."""
        with self._environment("valid") as env:
            opening = env.reset(2026)
            self.assertEqual(opening.turn, 0)
            self.assertEqual(list(opening.nation_observations), [0])
            self.assertEqual(list(opening.settlement_observations), [0, 1])
            self.assertEqual(opening.nation_observations[0]["treasury"], 3)
            self.assertEqual(opening.settlement_observations[0]["gold"], 0)

            request = _request()
            result = env.step(request)
            self.assertEqual(self.trace.read_bytes(), serialize_step_request(request))
            self.assertEqual(json.loads(self.trace.read_bytes()),
                             json.loads(FIXTURE.read_text(encoding="utf-8"))[-1]["request"])
            self.assertEqual(result.state.turn, 1)
            self.assertTrue(result.state.episode_ended)
            self.assertEqual(result.nation_decisions[0].nation_id, 0)
            self.assertEqual(result.settlement_decisions[0].settlement_id, 0)
            self.assertEqual(result.settlement_decisions[0].results[0]["kind"], "order_caravan")

    def test_decodes_optional_tile_commute_multiplier(self):
        with self._environment("commute_multiplier") as env:
            tiles = env.reset().settlement_observations[0]["territory"]
            self.assertEqual(tiles[0]["commute_multiplier"], 0.0)
            self.assertEqual(tiles[1]["commute_multiplier"], 0.75)
            self.assertNotIn("commute_multiplier", tiles[2])

    def test_returned_observations_are_independent_of_reply_validation(self):
        """Verify that mutating returned observations does not change validation of the next reply."""
        with self._environment("valid") as env:
            opening = env.reset()
            opening.settlement_observations[0]["nation"]["nation_id"] = 1
            opening.nation_observations.clear()
            self.assertEqual(env.step(_request()).state.turn, 1)

    def test_preserves_serialized_replay_bytes(self):
        """Verify that replay submits the original serialized request bytes."""
        wire = json.dumps(json.loads(serialize_step_request(_request()))).encode("utf-8") + b"\n"
        with self._environment("valid") as env:
            env.reset()
            self.assertEqual(env.step_serialized(wire).state.turn, 1)
            self.assertEqual(self.trace.read_bytes(), wire)

    def test_confirmed_error_preserves_opening_and_does_not_retry(self):
        """Verify that a confirmed rejection leaves the opening intact and sends the step only once."""
        request = _request()
        stale = TurnRequest(1, request.nation_decisions, request.settlement_decisions)
        with self._environment("stale") as env:
            env.reset()
            with self.assertRaises(StepRejected) as context:
                env.step(stale)
            self.assertEqual(context.exception.code, "stale_turn")
            self.assertEqual(context.exception.turn, 0)
            self.assertEqual(self.trace.read_bytes(), serialize_step_request(stale))
            self.assertEqual(env.step(request).state.turn, 1)
            self.assertEqual(self.trace.read_bytes(), serialize_step_request(stale) + serialize_step_request(request))

    def test_uncertain_reply_closes_process_and_never_resubmits(self):
        """Verify that an uncertain reply closes the bridge and prevents resubmitting the step."""
        for mode in (
            "eof", "invalid_json", "wrong_turn", "wrong_index", "wrong_kind",
            "wrong_actor", "wrong_lifecycle", "versioned_state", "error_turn", "timeout",
        ):
            with self.subTest(mode=mode), self._environment(mode, timeout_s=0.5) as env:
                self.trace.unlink(missing_ok=True)
                env.reset()
                request = _request()
                with self.assertRaises(StepOutcomeUnknown):
                    env.step(request)
                self.assertIsNotNone(self.process.poll())
                with self.assertRaisesRegex(BridgeError, "closed"):
                    env.step(request)
                self.assertEqual(self.trace.read_bytes(), serialize_step_request(request))

    def test_deadline_also_bounds_a_blocked_pipe_write(self):
        """Verify that writing a request to a full pipe is bounded by the bridge deadline."""
        with self._environment("blocked_write", timeout_s=0.5) as env:
            env.reset()
            request = TurnRequest(0, [NationDecision(0, [{"type": "x" * 1_000_000}])], [])
            started = monotonic()
            with self.assertRaisesRegex(StepOutcomeUnknown, "deadline"):
                env.step(request)
            self.assertLess(monotonic() - started, 5)
            self.assertIsNotNone(self.process.poll())
            self.assertFalse(self.trace.exists())
