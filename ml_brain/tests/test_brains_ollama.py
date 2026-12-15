"""Exercise the Ollama backend's requests and replies without a server."""

from io import BytesIO
import json
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from ml_brain import DecisionContext, NationModelAgent
from ml_brain.__main__ import _Runtime, _build_backend
from ml_brain.backends.base import ModelRequest
from ml_brain.backends.ollama import OllamaBackend
from ml_brain.policies.agents import BackendError

_TRANSPORT = "ml_brain.backends.ollama.HTTPConnection"
_CHOICE = {"kind": "actions", "actions": [{"type": "set_tax_rate", "rate": 0.15}]}


class ResponseBody(BytesIO):
    def __init__(self, value, *, status=200):
        """A byte stream with the given HTTP status."""
        super().__init__(value)
        self.status = status


def chat_reply(content, *, done_reason="stop", prompt_tokens=900, output_tokens=20):
    """A non-streamed reply of Ollama's chat endpoint."""
    return ResponseBody(json.dumps({
        "model": "qwen2.5:7b",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": done_reason,
        "prompt_eval_count": prompt_tokens,
        "eval_count": output_tokens,
    }).encode())


def transport_for(response):
    """A mock HTTP connection that answers with `response`."""
    connection = Mock()
    connection.getresponse.return_value = response
    return connection


def request(seed=17):
    """A nation request with a minimal schema."""
    return ModelRequest("prompt", {"type": "object"}, 1, "nation", seed)


class OllamaBackendTest(unittest.TestCase):
    def test_a_request_asks_for_greedy_seeded_output_in_the_decision_schema(self):
        """The prompt, schema, context size and token cap reach the chat endpoint."""
        connection = transport_for(chat_reply(json.dumps(_CHOICE)))
        backend = OllamaBackend(model="qwen2.5:7b", context_tokens=8192, max_output_tokens=256)
        with patch(_TRANSPORT, return_value=connection) as transport:
            reply = backend.generate(request(seed=2**40 + 5), monotonic() + 5)

        self.assertEqual(transport.call_args.args, ("localhost", 11434))
        method, path = connection.request.call_args.args
        body = json.loads(connection.request.call_args.kwargs["body"])
        self.assertEqual((method, path), ("POST", "/api/chat"))
        self.assertEqual(body["model"], "qwen2.5:7b")
        self.assertEqual(body["messages"], [{"role": "user", "content": "prompt"}])
        self.assertEqual(body["format"], {"type": "object"})
        self.assertIs(body["stream"], False)
        self.assertEqual(body["options"], {
            "temperature": 0, "seed": (2**40 + 5) % 2**31, "num_ctx": 8192, "num_predict": 256,
        })
        self.assertEqual(reply.status, "ok")
        self.assertEqual(json.loads(reply.text), _CHOICE)
        self.assertEqual((reply.input_tokens, reply.output_tokens, reply.model), (900, 20, "qwen2.5:7b"))
        self.assertIsNotNone(reply.elapsed_s)

    def test_a_model_agent_decodes_the_reply_into_a_choice(self):
        """The shared codec turns the model's JSON into a nation choice."""
        backend = OllamaBackend(model="qwen2.5:7b")
        agent = NationModelAgent(backend)
        context = DecisionContext(0, 0, "nation", ("set_tax_rate",), 17, monotonic() + 5)
        observation = {"treasury": 3, "tax_rate": 0.1, "settlements": []}
        with patch(_TRANSPORT, return_value=transport_for(chat_reply(json.dumps(_CHOICE)))):
            self.assertEqual(agent.decide(observation, context), _CHOICE)
        with patch(_TRANSPORT, return_value=transport_for(ResponseBody(b"", status=500))):
            with self.assertRaises(BackendError):
                agent.decide(observation, context)

    def test_cut_off_or_malformed_replies_are_errors(self):
        """A reply stopped by the token cap, a prompt filling the context, a failed
        request or a body that is not JSON leaves no decision."""
        backend = OllamaBackend(model="qwen2.5:7b", context_tokens=4096, max_output_tokens=256)
        for response in (
            chat_reply(json.dumps(_CHOICE), done_reason="length"),
            chat_reply(json.dumps(_CHOICE), prompt_tokens=4090, output_tokens=6),
            ResponseBody(b"{}"),
            ResponseBody(b"not json"),
            ResponseBody(json.dumps({"error": "model not found"}).encode(), status=404),
        ):
            with patch(_TRANSPORT, return_value=transport_for(response)):
                self.assertEqual(backend.generate(request(), monotonic() + 5).status, "error")
        with patch(_TRANSPORT, side_effect=ConnectionRefusedError):
            self.assertEqual(backend.generate(request(), monotonic() + 5).status, "error")

    def test_a_temperature_above_zero_samples_with_the_actors_seed(self):
        """Sampling is configurable and still seeded per request."""
        connection = transport_for(chat_reply(json.dumps(_CHOICE)))
        backend = OllamaBackend(model="qwen2.5:7b", temperature=0.7)
        with patch(_TRANSPORT, return_value=connection):
            backend.generate(request(seed=99), monotonic() + 5)
        options = json.loads(connection.request.call_args.kwargs["body"])["options"]
        self.assertEqual((options["temperature"], options["seed"]), (0.7, 99))
        self.assertEqual(backend.identity().settings["decoding"], "sampled")

    def test_an_elapsed_deadline_or_a_closed_backend_starts_no_request(self):
        """Nothing is sent after the deadline or after closing."""
        backend = OllamaBackend(model="qwen2.5:7b")
        with patch(_TRANSPORT) as transport:
            self.assertEqual(backend.generate(request(), monotonic() - 1).status, "timeout")
            backend.close()
            self.assertEqual(backend.generate(request(), monotonic() + 5).status, "error")
        transport.assert_not_called()
        self.assertEqual(backend.identity().provider, "ollama")
        self.assertEqual(backend.identity().model, "qwen2.5:7b")

    def test_invalid_settings_are_rejected(self):
        """The model is required and the token limits must fit together."""
        for options in (
            {"model": ""},
            {"model": "qwen 7b"},
            {"model": "qwen2.5:7b", "port": 0},
            {"model": "qwen2.5:7b", "context_tokens": 0},
            {"model": "qwen2.5:7b", "context_tokens": 512, "max_output_tokens": 512},
            {"model": "qwen2.5:7b", "temperature": -0.1},
            {"model": "qwen2.5:7b", "temperature": 2.5},
        ):
            with self.assertRaises(ValueError, msg=options):
                OllamaBackend(**options)

    def test_a_run_configuration_can_select_an_ollama_backend(self):
        """The CLI accepts the ollama kind with its options and requires a model."""
        config = {
            "version": 1, "actor_timeout_s": 60, "turn_decision_timeout_s": 120, "bridge_timeout_s": 5,
            "backends": {"qwen": {"kind": "ollama", "model": "qwen2.5:7b", "context_tokens": 16384}},
            "agents": {"nation_llm": {"kind": "model", "role": "nation", "backend": "qwen"}},
        }
        runtime = _Runtime.from_config(config)
        self.assertEqual(runtime.roles, {"nation_llm": "nation"})
        backend = _build_backend(runtime.backends["qwen"])
        self.assertIsInstance(backend, OllamaBackend)
        self.assertEqual(backend.identity().settings["context_tokens"], 16384)
        for spec in ({"kind": "ollama"}, {"kind": "ollama", "model": "qwen2.5:7b", "top_k": 1}):
            with self.assertRaises(ValueError):
                _Runtime.from_config({**config, "backends": {"qwen": spec}})


if __name__ == "__main__":
    unittest.main()
