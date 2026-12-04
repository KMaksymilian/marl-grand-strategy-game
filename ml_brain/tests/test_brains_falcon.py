"""Exercise the Falcon subprocess transport without loading model weights."""

import sys
from time import monotonic
import unittest

from marl_env.brains import DecisionContext, ModelBackend, ModelRequest, NationModelAgent, SettlementModelAgent
from marl_env.brains.backends.falcon import FALCON_MODEL, FALCON_REVISION, FalconBackend, FalconMeasurement
from marl_env.brains.codec import InvalidChoiceError


FAKE_WORKER = r'''
import json
import sys
import time

for line in sys.stdin.buffer:
    request = json.loads(line.decode("utf-8"))
    prompt = request["prompt"]
    if prompt == "slow":
        time.sleep(20)
    if prompt == "invalid envelope":
        print("bad worker JSON", flush=True)
        continue
    if prompt == "exit":
        sys.exit(7)
    kind = "subsidize" if request["role"] == "nation" else "clear_market_offers"
    action = {"type": kind}
    if kind == "subsidize":
        action.update(settlement_id=2, gold=3, resources={})
    text = "bad model JSON" if "invalid model JSON" in prompt else json.dumps({
        "kind": "actions", "actions": [action],
    })
    print(json.dumps({
        "status": "ok", "text": text, "inference_s": 0.25,
        "input_tokens": 9, "output_tokens": 4, "peak_rss_bytes": 4096,
        "peak_cuda_reserved_bytes": None,
    }), flush=True)
    if prompt == "pause after reply":
        time.sleep(20)
'''


class FalconBackendTest(unittest.TestCase):
    def setUp(self):
        self.backend = FalconBackend(worker_command=[sys.executable, "-u", "-c", FAKE_WORKER])
        self.addCleanup(self.backend.close)

    def generate(self, prompt, timeout=5):
        request = ModelRequest(prompt, {}, 1, "nation", 2026)
        return self.backend.generate(request, monotonic() + timeout)

    def test_worker_accepts_both_model_facades_and_returns_usage(self):
        backend: ModelBackend = self.backend
        nation = NationModelAgent(backend)
        settlement = SettlementModelAgent(backend)
        nation_context = DecisionContext(0, 0, "nation", ("subsidize",), 2026, monotonic() + 5)
        self.assertEqual(nation.decide({}, nation_context), {"kind": "actions", "actions": [{
            "type": "subsidize", "settlement_id": 2, "gold": 3, "resources": {},
        }]})
        process = self.backend._process
        settlement_context = DecisionContext(0, 2, "settlement", ("clear_market_offers",), 2026, monotonic() + 5)
        self.assertEqual(settlement.decide({}, settlement_context), {
            "kind": "actions", "actions": [{"type": "clear_market_offers"}],
        })
        reply = self.generate("normal")
        self.assertEqual((reply.status, reply.input_tokens, reply.output_tokens), ("ok", 9, 4))
        self.assertEqual(self.backend.last_measurement, FalconMeasurement(0.25, 4096, None))
        self.assertIs(self.backend._process, process)
        identity = backend.identity()
        self.assertEqual((identity.model, identity.revision), (FALCON_MODEL, FALCON_REVISION))
        self.assertEqual(identity.settings["decoding"], "greedy")

    def test_model_json_is_validated_by_the_facade(self):
        agent = NationModelAgent(self.backend)
        context = DecisionContext(0, 0, "nation", ("subsidize",), 2026, monotonic() + 5)
        with self.assertRaises(InvalidChoiceError):
            agent.decide({"marker": "invalid model JSON"}, context)

    def test_invalid_worker_json_and_early_exit_reap_the_process(self):
        for prompt in ("invalid envelope", "exit"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.generate("warmup").status, "ok")
                process = self.backend._process
                self.assertEqual(self.generate(prompt).status, "error")
                self.assertIsNotNone(process.poll())
                self.assertIsNone(self.backend._process)
                self.assertIsNone(self.backend.last_measurement)

    def test_timeout_kills_worker_and_later_call_launches_a_fresh_one(self):
        self.assertEqual(self.generate("warmup").status, "ok")
        previous = self.backend._process
        started = monotonic()
        self.assertEqual(self.generate("slow", timeout=0.1).status, "timeout")
        self.assertLess(monotonic() - started, 2)
        self.assertIsNotNone(previous.poll())
        self.assertIsNone(self.backend._process)
        self.assertEqual(self.generate("normal").status, "ok")
        self.assertIsNot(self.backend._process, previous)

    def test_deadline_also_bounds_a_blocked_write(self):
        self.assertEqual(self.generate("pause after reply").status, "ok")
        previous = self.backend._process
        started = monotonic()
        self.assertEqual(self.generate("x" * (1024 * 1024), timeout=0.1).status, "timeout")
        self.assertLess(monotonic() - started, 2)
        self.assertIsNotNone(previous.poll())
        self.assertEqual(self.generate("normal").status, "ok")

    def test_expired_deadline_does_not_start_worker_and_close_is_idempotent(self):
        self.assertEqual(self.generate("past deadline", timeout=-1).status, "timeout")
        self.assertIsNone(self.backend._process)
        self.assertEqual(self.generate("warmup").status, "ok")
        previous = self.backend._process
        self.backend.close()
        self.backend.close()
        self.assertIsNotNone(previous.poll())
        self.assertEqual(self.generate("closed").status, "error")
