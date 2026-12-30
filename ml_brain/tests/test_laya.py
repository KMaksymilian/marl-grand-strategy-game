"""Laya answers Jev's planner through a local laya-serve: forwarding, server limits and configuration."""

from contextlib import closing
import json
import os
from pathlib import Path
from time import monotonic
import tomllib
import unittest
from unittest.mock import patch

from ml_brain import SettlementModelAgent
from ml_brain.__main__ import _Runtime, _build_backend
from ml_brain.backends.jev import JevProviderError
from ml_brain.backends.jev_transport import JevHTTPError
from ml_brain.backends.laya import MAX_OPTIONS, MAX_QUESTIONS, LayaBackend, LayaTransport
from ml_brain.backends.local_decision import DecisionModelError
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.policies.space import PolicySpace
from ml_brain.tests.helpers.jev import SETTLEMENT, make_context

_HTTP = "ml_brain.backends.laya.HTTPConnection"
ROOT = Path(__file__).resolve().parents[2]


class Reply:
    def __init__(self, status, data):
        self.status, self._data = status, data

    def read(self, limit):
        return self._data[:limit]


class FakeLaya:
    """A laya-serve whose decision head prefers the options named by `pick`, recording each request."""

    def __init__(self, pick, *, status=200, usage=None, answers=None):
        self.pick, self.status, self.answers = pick, status, answers
        self.usage = usage or {"input_tokens": 300, "output_tokens": 0, "truncated": False}
        self.requests, self.addresses = [], []

    def __call__(self, host, port, timeout):
        fake = self

        class Connection:
            def request(self, method, path, body, headers):
                fake.addresses.append((host, port, method, path))
                fake.requests.append(json.loads(body))

            def getresponse(self):
                questions = fake.requests[-1]["questions"]
                answers = fake.answers if fake.answers is not None else {
                    name: {"type": "choice", "choice": fake.pick(list(q["criteria"])),
                           "probabilities": {key: 1 / len(q["criteria"]) for key in q["criteria"]},
                           "confidence": 0.5}
                    for name, q in questions.items()
                }
                payload = {"model": "laya-rl-agent", "answers": answers, "usage": fake.usage,
                           "routing": {"model": "vega"}}
                return Reply(fake.status, json.dumps(payload).encode())

            def close(self):
                pass

        return Connection()


def system_one(questions, state="{\"turn\":7}"):
    """A System One request as JevBackend encodes it."""
    return json.dumps({"model": "vega-u", "state": state, "questions": questions}).encode()


def choice(instructions, keys):
    return {"type": "choice", "instructions": instructions, "criteria": {key: f"about {key}" for key in keys}}


class TransportTest(unittest.TestCase):
    def test_a_request_is_forwarded_with_the_checkpoint_and_reading_length(self):
        """All questions go in one request; the reply names our model and keeps only legal choices."""
        server = FakeLaya(lambda keys: keys[-1])
        transport = LayaTransport()
        with patch(_HTTP, side_effect=server):
            reply = json.loads(transport(system_one({
                "decision": choice("Which command?", ["stop", "construct"]),
                "site": choice("Which site?", ["value_0", "value_1", "value_2"]),
            }), "", monotonic() + 5))
        self.assertEqual(server.addresses, [("127.0.0.1", 8000, "POST", "/v1/systemone")])
        request = server.requests[0]
        self.assertEqual((request["model"], request["max_len"], request["state"]),
                         ("vega", 8192, "{\"turn\":7}"))
        self.assertEqual(set(request["questions"]), {"decision", "site"})
        self.assertEqual(reply["model"], "vega-u")
        self.assertEqual({name: answer["choice"] for name, answer in reply["answers"].items()},
                         {"decision": "construct", "site": "value_2"})
        self.assertEqual(reply["usage"], {"input_tokens": 300, "output_tokens": 0, "cached_tokens": 0})
        self.assertEqual((transport.requests, transport.truncated), (1, 0))

    def test_the_server_limits_are_kept(self):
        """More questions than a request takes are split; a large question is a knockout."""
        server = FakeLaya(lambda keys: max(keys, key=lambda key: int(key.removeprefix("value_"))))
        questions = {f"q{index}": choice("Which?", ["value_0", "value_1"]) for index in range(MAX_QUESTIONS + 6)}
        questions["big"] = choice("Which value?", [f"value_{index}" for index in range(2 * MAX_OPTIONS + 30)])
        with patch(_HTTP, side_effect=server):
            reply = json.loads(LayaTransport()(system_one(questions), "", monotonic() + 5))
        self.assertEqual(reply["answers"]["big"]["choice"], f"value_{2 * MAX_OPTIONS + 29}")
        self.assertEqual(len(reply["answers"]), MAX_QUESTIONS + 7)
        sizes = [[len(q["criteria"]) for q in request["questions"].values()] for request in server.requests]
        self.assertEqual(sizes, [[2] * MAX_QUESTIONS, [2] * 6, [MAX_OPTIONS, MAX_OPTIONS, 30], [3]])

    def test_truncated_states_are_counted(self):
        """A state cut by the server still decides, but is counted."""
        server = FakeLaya(lambda keys: keys[0], usage={"input_tokens": 8192, "truncated": True})
        transport = LayaTransport()
        with patch(_HTTP, side_effect=server):
            transport(system_one({"decision": choice("Which?", ["stop", "construct"])}), "", monotonic() + 5)
        self.assertEqual(transport.truncated, 1)

    def test_failures_leave_no_answer(self):
        """A server error, an illegal or missing choice or an oversized state is an error."""
        request = system_one({"decision": choice("Which command?", ["stop", "construct"])})
        with patch(_HTTP, side_effect=FakeLaya(lambda keys: keys[0], status=422)), \
                self.assertRaises(JevHTTPError):
            LayaTransport()(request, "", monotonic() + 5)
        for answers in ({}, {"decision": {"type": "choice", "choice": "attack"}}):
            with patch(_HTTP, side_effect=FakeLaya(None, answers=answers)), \
                    self.assertRaises(DecisionModelError, msg=answers):
                LayaTransport()(request, "", monotonic() + 5)
        with self.assertRaises(DecisionModelError):
            LayaTransport()(system_one({"decision": choice("Which?", ["a", "b"])}, state="x" * 50_001),
                            "", monotonic() + 5)

    def test_invalid_settings_are_rejected(self):
        """The checkpoint, the address and the reading length must be usable."""
        for options in ({"checkpoint": ""}, {"host": "local host"}, {"port": 0}, {"max_len": 100_000}):
            with self.assertRaises(ValueError, msg=options):
                LayaTransport(**options)
        with self.assertRaises(ValueError):
            LayaBackend(model_id="convaiinnovations/laya")


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("TYPESAFE_API_KEY", None)

    def test_the_jev_planner_decides_with_laya(self):
        """A settlement's packet is planned as with Jev and answered by Laya."""
        picks = iter(("clear_market_offers", "stop"))
        server = FakeLaya(lambda keys: next(picks))
        context = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)
        replies = []
        with patch(_HTTP, side_effect=server), \
                closing(LayaBackend(strategy="sequential", compact=False)) as backend:
            decision = SettlementModelAgent(backend).decide(SETTLEMENT, context, on_reply=replies.append)
            identity = backend.identity()
        self.assertEqual(decision, {"kind": "actions", "actions": [{"type": "clear_market_offers"}]})
        self.assertEqual((replies[-1].status, replies[-1].model, replies[-1].api_calls),
                         ("ok", "vega-u", 2))
        self.assertEqual((identity.provider, identity.model), ("laya", "vega-u"))
        self.assertEqual((identity.settings["laya_checkpoint"], identity.settings["max_len"]), ("vega", 8192))
        self.assertEqual(identity.settings["max_connections"], 1)

    def test_a_server_error_is_a_provider_error_of_the_decision(self):
        """The planner reports a failed server like a failed TypeSafe request."""
        context = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)
        with patch(_HTTP, side_effect=FakeLaya(lambda keys: keys[0], status=500)), \
                closing(LayaBackend(strategy="sequential", compact=False)) as backend, \
                self.assertRaises(JevProviderError):
            SettlementModelAgent(backend).decide(SETTLEMENT, context)


class ConfigurationTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("TYPESAFE_API_KEY", None)

    def config(self, **overrides):
        return {
            "version": 1, "actor_timeout_s": 60, "turn_decision_timeout_s": 120, "bridge_timeout_s": 5,
            "decision_contract": {"version": 3, "command_limit": 5},
            "backends": {"laya": {"kind": "laya", "max_len": 1024,
                                  "space": {"version": "discrete-v1", "top_k": "all"}}},
            "agents": {"settlement_laya": {"kind": "model", "role": "settlement", "backend": "laya"}},
            **overrides,
        }

    def test_a_run_configuration_selects_the_laya_backend(self):
        """The CLI builds it with the planner's space; unknown options are refused."""
        runtime = _Runtime.from_config(self.config())
        with closing(_build_backend(runtime.backends["laya"])) as backend:
            self.assertIsInstance(backend, LayaBackend)
            self.assertEqual(backend._space, PolicySpace(top_k=None))
            self.assertEqual(backend.identity().settings["max_len"], 1024)
        for spec in ({"kind": "laya", "context_tokens": 8192}, {"kind": "laya", "space": {"version": "v0"}}):
            with self.assertRaises(ValueError, msg=spec):
                _build_backend(_Runtime.from_config(self.config(backends={"laya": spec})).backends["laya"])

    def test_laya_requires_the_v3_decision_contract(self):
        """As with Jev, a run without [decision_contract] is refused before it starts."""
        config = self.config()
        del config["decision_contract"]
        runtime = _Runtime.from_config(config)
        with self.assertRaisesRegex(ValueError, "decision_contract"):
            runtime.validate(AssignmentPolicy.from_config({"defaults": {"settlement": "settlement_laya"}}))

    def test_the_shipped_configurations_match_the_other_models_runs(self):
        """Laya's runs use the scenarios, contract and planner settings of the SII runs."""
        directory = ROOT / "scenarios" / "experiments"
        for name in ("smoke", "continental"):
            config = tomllib.loads((directory / f"laya-{name}.toml").read_text("utf-8"))
            other = tomllib.loads((directory / f"local-decision-{name}.toml").read_text("utf-8"))
            runtime = _Runtime.from_config(config)
            runtime.validate(AssignmentPolicy.from_config(config["assignment"]))
            for key in ("scenario", "scenario_seed", "policy_seed", "expected_turn_limit", "decision_contract"):
                self.assertEqual(config[key], other[key], msg=(name, key))
            self.assertEqual(config["backends"]["laya"]["space"], other["backends"]["local"]["space"])
            self.assertEqual(set(config["assignment"]["defaults"].values()), {"laya_nation", "laya_settlement"})
            with closing(_build_backend(runtime.backends["laya"])) as backend:
                self.assertEqual(backend._space, PolicySpace())


if __name__ == "__main__":
    unittest.main()
