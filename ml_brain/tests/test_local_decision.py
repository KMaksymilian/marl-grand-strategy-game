"""The local decision model answers Jev's planner offline: prompts, readout, knockout and configuration."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
from time import monotonic
import tomllib
import unittest
from unittest.mock import patch

from ml_brain import SettlementModelAgent
from ml_brain.__main__ import _Runtime, _build_backend
from ml_brain.backends.jev import JevProviderError
from ml_brain.backends.jev_transport import JevHTTPError
from ml_brain.backends.local_decision import (
    DEFAULT_MODEL, GROUP_SIZE, DecisionModelError, LocalDecisionBackend, OllamaDecisionTransport,
    decision_prompt, option_probabilities,
)
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.policies.space import PolicySpace
from ml_brain.tests.helpers.jev import SETTLEMENT, make_context

_HTTP = "ml_brain.backends.local_decision.HTTPConnection"
_OPTION = re.compile(r"^\(([A-Z])\) ([^:]+): ", re.MULTILINE)
ROOT = Path(__file__).resolve().parents[2]


class Reply:
    def __init__(self, status, data):
        self.status, self._data = status, data

    def read(self, limit):
        return self._data[:limit]


class FakeOllama:
    """An Ollama server whose model prefers the options named by `pick`, recording each request."""

    def __init__(self, pick, *, status=200, extra=None):
        self.pick, self.status, self.extra = pick, status, extra or {}
        self.requests, self.addresses = [], []

    def __call__(self, host, port, timeout):
        fake = self

        class Connection:
            def request(self, method, path, body, headers):
                fake.addresses.append((host, port, method, path))
                fake.requests.append(json.loads(body))

            def getresponse(self):
                prompt = fake.requests[-1]["prompt"]
                labels = dict((key, label) for label, key in _OPTION.findall(prompt))
                chosen = labels.get(fake.pick(list(labels)))
                alternatives = [{"token": " ", "logprob": -0.5}]
                alternatives += [
                    {"token": label, "logprob": -0.1 if label == chosen else -3.0} for label in labels.values()
                ]
                payload = {
                    "model": DEFAULT_MODEL, "response": chosen, "done": True,
                    "prompt_eval_count": 100, "prompt_eval_cached_count": 40, "eval_count": 1,
                    "logprobs": [{"token": chosen, "logprob": -0.1, "top_logprobs": alternatives}],
                    **fake.extra,
                }
                return Reply(fake.status, json.dumps(payload).encode())

            def close(self):
                pass

        return Connection()


def system_one(questions, state="{\"turn\":7}"):
    """A System One request as JevBackend encodes it."""
    return json.dumps({"model": "sii-decision-4b-q8_0", "state": state, "questions": questions}).encode()


def choice(instructions, keys):
    return {"type": "choice", "instructions": instructions, "criteria": {key: f"about {key}" for key in keys}}


class PromptAndReadoutTest(unittest.TestCase):
    def test_the_prompt_follows_the_reference_layout_and_ends_at_the_cue(self):
        """State, question and lettered options in one user turn, no thinking, then the answer cue."""
        prompt = decision_prompt("{\"wood\":3}", "Which command?", {"stop": "Finish", "construct": "construct"})
        self.assertEqual(prompt, (
            "<|im_start|>user\nState:\n{\"wood\":3}\nQuestion: Which command?\nOptions:\n"
            "(A) stop: Finish\n(B) construct: construct<|im_end|>\n"
            "<|im_start|>assistant\n<think>\n\n</think>\n\nThe correct answer is ("
        ))

    def test_probabilities_are_normalized_over_the_asked_letters_only(self):
        """Other tokens and letters beyond the options are ignored; missing letters get zero."""
        alternatives = [
            {"token": "B", "logprob": -0.2}, {"token": " ", "logprob": -0.1}, {"token": "A", "logprob": -1.0},
            {"token": "Z", "logprob": -0.05}, {"token": "D", "logprob": -0.3},
        ]
        probabilities = option_probabilities(alternatives, ["a", "b", "c"])
        self.assertEqual(set(probabilities), {"a", "b", "c"})
        self.assertAlmostEqual(sum(probabilities.values()), 1.0)
        self.assertEqual(probabilities["c"], 0.0)
        self.assertGreater(probabilities["b"], probabilities["a"])
        with self.assertRaises(DecisionModelError):
            option_probabilities([{"token": " ", "logprob": -0.1}], ["a", "b"])


class TransportTest(unittest.TestCase):
    def test_each_question_gets_one_next_token_request_and_a_choice_answer(self):
        """The request asks Ollama for letters' probabilities; the reply is System One's."""
        server = FakeOllama(lambda keys: keys[-1])
        transport = OllamaDecisionTransport()
        with patch(_HTTP, side_effect=server):
            reply = json.loads(transport(system_one({
                "decision": choice("Which command?", ["stop", "construct"]),
                "site": choice("Which site?", ["value_0", "value_1", "value_2"]),
            }), "", monotonic() + 5))
        self.assertEqual(reply["model"], "sii-decision-4b-q8_0")
        self.assertEqual({name: answer["choice"] for name, answer in reply["answers"].items()},
                         {"decision": "construct", "site": "value_2"})
        self.assertAlmostEqual(sum(reply["answers"]["site"]["probabilities"].values()), 1.0)
        self.assertEqual(reply["usage"], {"input_tokens": 200, "output_tokens": 2, "cached_tokens": 80})
        self.assertEqual(server.addresses[0], ("127.0.0.1", 11434, "POST", "/api/generate"))
        request = server.requests[0]
        self.assertEqual(request["model"], DEFAULT_MODEL)
        self.assertIs(request["raw"], True)
        self.assertIs(request["logprobs"], True)
        self.assertEqual(request["top_logprobs"], 20)
        self.assertEqual(request["options"], {"num_predict": 1, "temperature": 0, "num_ctx": 8192})
        self.assertIn("State:\n{\"turn\":7}\nQuestion: Which command?", request["prompt"])

    def test_more_options_than_a_group_are_decided_in_a_knockout(self):
        """Forty options take three groups and a final among their winners, always a legal key."""
        keys = [f"value_{index}" for index in range(40)]
        server = FakeOllama(lambda shown: max(shown, key=lambda key: int(key.removeprefix("value_"))))
        with patch(_HTTP, side_effect=server):
            reply = json.loads(OllamaDecisionTransport()(
                system_one({"decision": choice("Which value?", keys)}), "", monotonic() + 5,
            ))
        self.assertEqual(reply["answers"]["decision"]["choice"], "value_39")
        shown = [len(_OPTION.findall(request["prompt"])) for request in server.requests]
        self.assertEqual(shown, [GROUP_SIZE, GROUP_SIZE, 40 - 2 * GROUP_SIZE, 3])

    def test_failures_leave_no_answer(self):
        """A server error, a reply without letters or a prompt filling the context is an error."""
        request = system_one({"decision": choice("Which command?", ["stop", "construct"])})
        with patch(_HTTP, side_effect=FakeOllama(lambda keys: keys[0], status=500)), \
                self.assertRaises(JevHTTPError):
            OllamaDecisionTransport()(request, "", monotonic() + 5)
        with patch(_HTTP, side_effect=FakeOllama(lambda keys: None, extra={"logprobs": []})), \
                self.assertRaises(DecisionModelError):
            OllamaDecisionTransport()(request, "", monotonic() + 5)
        with patch(_HTTP, side_effect=FakeOllama(lambda keys: keys[0], extra={"prompt_eval_count": 8192})), \
                self.assertRaises(DecisionModelError):
            OllamaDecisionTransport()(request, "", monotonic() + 5)

    def test_invalid_settings_are_rejected(self):
        """The model, the address and the context must be usable."""
        for options in ({"model": ""}, {"host": "local host"}, {"port": 0}, {"context_tokens": 100}):
            with self.assertRaises(ValueError, msg=options):
                OllamaDecisionTransport(**options)
        with self.assertRaises(ValueError):
            LocalDecisionBackend(model_id="hf.co/model")


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("TYPESAFE_API_KEY", None)

    def test_the_jev_planner_decides_with_the_local_model(self):
        """A settlement's packet is planned as with Jev and answered by the local model."""
        picks = iter(("clear_market_offers", "stop"))
        server = FakeOllama(lambda keys: next(picks))
        context = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)
        replies = []
        with patch(_HTTP, side_effect=server), \
                closing(LocalDecisionBackend(strategy="sequential", compact=False)) as backend:
            decision = SettlementModelAgent(backend).decide(SETTLEMENT, context, on_reply=replies.append)
            identity = backend.identity()
        self.assertEqual(decision, {"kind": "actions", "actions": [{"type": "clear_market_offers"}]})
        self.assertEqual((replies[-1].status, replies[-1].model, replies[-1].api_calls),
                         ("ok", "sii-decision-4b-q8_0", 2))
        self.assertEqual((identity.provider, identity.model), ("ollama", "sii-decision-4b-q8_0"))
        self.assertEqual(identity.settings["ollama_model"], DEFAULT_MODEL)
        self.assertEqual(identity.settings["max_connections"], 1)

    def test_a_server_error_is_a_provider_error_of_the_decision(self):
        """The planner reports a failed server like a failed TypeSafe request."""
        context = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)
        with patch(_HTTP, side_effect=FakeOllama(lambda keys: keys[0], status=500)), \
                closing(LocalDecisionBackend(strategy="sequential", compact=False)) as backend, \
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
            "backends": {"local": {"kind": "local_decision", "context_tokens": 4096,
                                   "space": {"version": "discrete-v1", "top_k": "all"}}},
            "agents": {"settlement_local": {"kind": "model", "role": "settlement", "backend": "local"}},
            **overrides,
        }

    def test_a_run_configuration_selects_the_local_decision_backend(self):
        """The CLI builds it with the planner's space; unknown options are refused."""
        runtime = _Runtime.from_config(self.config())
        with closing(_build_backend(runtime.backends["local"])) as backend:
            self.assertIsInstance(backend, LocalDecisionBackend)
            self.assertEqual(backend._space, PolicySpace(top_k=None))
            self.assertEqual(backend.identity().settings["context_tokens"], 4096)
        for spec in ({"kind": "local_decision", "api_key": "x"},
                     {"kind": "local_decision", "space": {"version": "v0"}}):
            with self.assertRaises(ValueError, msg=spec):
                _build_backend(_Runtime.from_config(self.config(backends={"local": spec})).backends["local"])

    def test_the_local_model_requires_the_v3_decision_contract(self):
        """As with Jev, a run without [decision_contract] is refused before it starts."""
        config = self.config()
        del config["decision_contract"]
        runtime = _Runtime.from_config(config)
        with self.assertRaisesRegex(ValueError, "decision_contract"):
            runtime.validate(AssignmentPolicy.from_config({"defaults": {"settlement": "settlement_local"}}))

    def test_the_shipped_configurations_are_valid(self):
        """Both runs give every actor the local model on the planner settings of the Jev runs."""
        for name, scenario, turns in (("local-decision-smoke", "ml-brains-jev-demo", 4),
                                      ("local-decision-continental", "continental-training", 100)):
            config = tomllib.loads((ROOT / "scenarios" / "experiments" / f"{name}.toml").read_text("utf-8"))
            runtime = _Runtime.from_config(config)
            runtime.validate(AssignmentPolicy.from_config(config["assignment"]))
            self.assertEqual(config["scenario"], f"scenarios/{scenario}.toml")
            self.assertEqual(config["expected_turn_limit"], turns)
            self.assertEqual(set(config["assignment"]["defaults"].values()), {"local_nation", "local_settlement"})
            with closing(_build_backend(runtime.backends["local"])) as backend:
                self.assertEqual(backend._space, PolicySpace())


if __name__ == "__main__":
    unittest.main()
