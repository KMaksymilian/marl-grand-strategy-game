"""Exercise both contextual transports offline, including the actual wire codecs."""
import json
import os
import unittest
from unittest.mock import patch

from ml_brain import SettlementModelAgent
from ml_brain.strategies.contextual import ContextualOpenAI, request_bytes
from ml_brain.backends.jev import JevBackend, JevChoiceError
from ml_brain.backends.openai import _response
from ml_brain.policies.agents import BackendError
from ml_brain.policies.candidates import InvalidChoiceError
from ml_brain.encoding.context import provide
from ml_brain.policies.sequential import DomainConfig, build_packet
from ml_brain.tests.helpers.jev import SETTLEMENT, STAFFING, make_context, response
from ml_brain.tests.test_brains_openai import completion
from ml_brain.connection.contracts import DecisionContext


def context(turn):
    contract = turn.decision_contract
    return DecisionContext(turn.turn, 0, "settlement", turn.settlement_action_types,
                           0, float("inf"), contract.command_limit, contract.settlements[0], contract.version)


def packet(turn, kind, space=None, last=False):
    def select(state):
        stage = state.head.stage
        indices = state.head.valid_indices
        if stage.parameter == "type":
            return indices[stage.options.index("stop" if state.commands else kind)]
        if stage.parameter == "more":
            return indices[stage.options.index("add" if len(state.history) == 1 else "done")]
        return indices[-1 if last and stage.parameter in ("workers", "site") else 0]

    return build_packet(turn.settlement_observations[0], context(turn), turn.turn_limit-turn.turn,
                        select, domains=DomainConfig(space=space))


class ContextualText(unittest.TestCase):
    def setUp(self):
        # Avoid clearing and rebuilding the process environment on Windows.
        self.enterContext(patch.object(os, "environ", dict(os.environ, OPENAI_API_KEY="local-test-key",
                                                          TYPESAFE_API_KEY="local-test-key")))
        self.jev, self.openai = [], []

        def send(body, *_):
            self.jev.append(body)
            return response(list(json.loads(body)["questions"]["decision"]["criteria"])[-1], usage={"input_tokens": 9, "output_tokens": 2})

        def post(body, key, deadline, call):
            self.openai.append(body)
            view = json.loads(json.loads(body)["input"])
            return _response(completion({"index": view["candidates"][-1]["index"]}).read(), key, call)

        self.post = self.enterContext(patch("ml_brain.backends.openai._post", side_effect=post))
        self.backends = (JevBackend(transport=send, strategy="contextual-v1", max_requests=8),
                         ContextualOpenAI(model="gpt-4.1-mini", max_requests=8))
        for backend in self.backends:
            self.addCleanup(backend.close)

    def test_equal_packets_and_wire_sizes(self):
        context = make_context("settlement", STAFFING)
        packet, decisions = build_packet(SETTLEMENT, context, None, lambda s: s.head.valid_indices[-1],
                                         domains=DomainConfig())
        stages = [d.state for d in decisions if not d.forced]
        self.assertGreater(len(stages), 1)
        for backend in self.backends:
            replies = []
            choice = SettlementModelAgent(backend).decide(SETTLEMENT, context, on_reply=replies.append)
            self.assertEqual(choice, packet)
            self.assertEqual(replies[-1].status, "ok")
            self.assertEqual(replies[-1].api_calls, len(stages))
        for state, jev, llm in zip(stages, self.jev, self.openai, strict=True):
            view = json.loads(json.dumps(provide(state)))
            self.assertEqual(json.loads(json.loads(jev)["state"]), view)
            self.assertEqual(json.loads(json.loads(llm)["input"]), view)
            sizes = request_bytes(state)
            self.assertEqual((len(jev), len(llm)), (sizes["jev_bytes"], sizes["openai_bytes"]))
            self.assertEqual(json.loads(llm)["max_output_tokens"], 128)
            self.assertNotIn("observation", view)

    def test_reject_invalid_and_stop_without_retry(self):
        ctx = make_context("settlement", STAFFING)
        for value in (True, -1, 200000, "0"):
            self.post.side_effect = lambda body, key, deadline, call: _response(
                completion({"index": value}).read(), key, call)
            with self.assertRaises(InvalidChoiceError):
                self.backends[1].decide_candidates(SETTLEMENT, ctx)
        self.assertEqual(self.post.call_count, 4)
        self.backends[0]._transport = lambda *_: response("not_a_candidate")
        with self.assertRaises(JevChoiceError):
            self.backends[0].decide_candidates(SETTLEMENT, ctx)

    def test_shared_deadline_and_request_limit(self):
        self.backends[0]._settings["max_requests"] = self.backends[1].max_requests = 1
        for backend, sent in zip(self.backends, (self.jev, self.openai)):
            with self.assertRaises(TimeoutError):
                backend.decide_candidates(SETTLEMENT, make_context("settlement", STAFFING, timeout=-1))
            self.assertEqual(sent, [])
            with self.assertRaisesRegex(BackendError, "budget"):
                backend.decide_candidates(SETTLEMENT, make_context("settlement", STAFFING))
            self.assertEqual(len(sent), 1)

    @unittest.skipUnless(os.path.isfile(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")),
                         "build simulation_bridge")
    def test_confirmed_rust_workers(self):
        from dataclasses import replace
        from time import monotonic
        from ml_brain.connection.contracts import SettlementDecision, TurnRequest
        from ml_brain.training.batch import Plan, derive, environment

        def position(view):
            if view["parameter"] == "type":
                kind = "stop" if view["history"] else "set_building_workers"
                return next(i for i, row in enumerate(view["candidates"]) if row["value"] == kind)
            return len(view["candidates"])-1

        def post(body, key, deadline, call):
            view = json.loads(json.loads(body)["input"])
            return _response(completion({"index": view["candidates"][position(view)]["index"]}).read(),
                             key, call)

        def send(body, *_):
            view = json.loads(json.loads(body)["state"])
            return response(f"value_{position(view)}")

        self.backends[0]._transport = send
        self.post.side_effect = post
        p = Plan()
        for backend in self.backends:
            with environment(p) as env:
                turn = env.reset(derive(p.seed, "validation", 1))
                ctx = replace(context(turn), deadline=monotonic()+10)
                choice = SettlementModelAgent(backend).decide(turn.settlement_observations[0], ctx)
                self.assertEqual(choice, packet(turn, "set_building_workers", last=True)[0])
                result = env.step(TurnRequest(turn.turn, (), (SettlementDecision(0, choice["actions"]),)))
                self.assertEqual(result.settlement_decisions[0].results[0]["outcome"]["status"], "applied")
                self.assertGreater(result.state.settlement_observations[0]["last_turn"]["produced"]["Grain"], 0)
