"""Exercise OpenAI Responses request and response handling without network or credentials."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from marl_env.brains import DecisionContext, NationModelAgent, SettlementModelAgent
from marl_env.brains.agents import BackendError
from marl_env.brains.backends.openai import OpenAIBackend
from marl_env.brains.codec import DecisionCodec, InvalidChoiceError


_KEY = "sk-test-authorization-sentinel"
_PROMPT_VALUE = "private-observation-sentinel"
_REQUEST_MODEL = "gpt-5.4-mini"
_EFFECTIVE_MODEL = "gpt-5.4-mini-2026-03-17"
_TRANSPORT = "marl_env.brains.backends.openai.HTTPSConnection"


class ResponseBody(BytesIO):
    def __init__(self, value, *, status=200):
        super().__init__(value)
        self.status = status


def completion(choice=None, *, content=None, status="completed", model=_EFFECTIVE_MODEL):
    if content is None:
        content = {"type": "output_text", "text": json.dumps({"decision": choice})}
    return ResponseBody(json.dumps({
        "object": "response",
        "status": status,
        "model": model,
        "usage": {"input_tokens": 40, "output_tokens": 12, "total_tokens": 52},
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "role": "assistant", "status": "completed", "content": [content]},
        ],
    }).encode())


def transport_for(response):
    connection = Mock()
    connection.getresponse.return_value = response
    return connection


def context(role="nation", actions=("subsidize",), *, timeout=2):
    return DecisionContext(0, 0, role, actions, 12, monotonic() + timeout)


class OpenAIBackendTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": _KEY})
        env.start()
        self.addCleanup(env.stop)
        self.backend = OpenAIBackend(model=_REQUEST_MODEL, max_output_tokens=128)
        self.addCleanup(self.backend.close)

    def test_strict_role_schema_and_real_facades_share_the_codec(self):
        cases = [
            (
                NationModelAgent(self.backend), "nation", ("subsidize", "set_tax_rate"),
                {
                    "kind": "actions",
                    "actions": [
                        {"type": "subsidize", "settlement_id": 1, "gold": None,
                         "resources": [{"resource": "Wood", "amount": 2}]},
                        {"type": "subsidize", "settlement_id": 1, "gold": 3, "resources": None},
                    ],
                },
                {
                    "kind": "actions",
                    "actions": [
                        {"type": "subsidize", "settlement_id": 1, "resources": {"Wood": 2}},
                        {"type": "subsidize", "settlement_id": 1, "gold": 3},
                    ],
                },
            ),
            (
                SettlementModelAgent(self.backend), "settlement", ("clear_market_offers", "construct"),
                {"kind": "actions", "actions": [{"type": "clear_market_offers"}]},
                {"kind": "actions", "actions": [{"type": "clear_market_offers"}]},
            ),
        ]
        for agent, role, kinds, provider_choice, expected in cases:
            with self.subTest(role=role):
                replies = []
                transport = transport_for(completion(provider_choice))
                with patch(_TRANSPORT, return_value=transport) as connection:
                    decision = agent.decide({"test": _PROMPT_VALUE}, context(role, kinds), on_reply=replies.append)
                self.assertEqual(decision, expected)
                (reply,) = replies
                self.assertEqual((reply.status, reply.model, reply.input_tokens, reply.output_tokens),
                                 ("ok", _EFFECTIVE_MODEL, 40, 12))
                self.assertGreaterEqual(reply.elapsed_s, 0)
                connection.assert_called_once()
                self.assertEqual(connection.call_args.args, ("api.openai.com",))
                self.assertGreater(connection.call_args.kwargs["timeout"], 0)
                transport.connect.assert_called_once()
                transport.close.assert_called_once()
                transport.request.assert_called_once()
                self.assertEqual(transport.request.call_args.args, ("POST", "/v1/responses"))
                headers = transport.request.call_args.kwargs["headers"]
                self.assertEqual(headers["Authorization"], f"Bearer {_KEY}")
                body = json.loads(transport.request.call_args.kwargs["body"])
                self.assertEqual(body["model"], _REQUEST_MODEL)
                self.assertEqual(body["max_output_tokens"], 128)
                self.assertFalse(body["store"])
                self.assertNotIn(_KEY, str(body))
                self.assertIn(_PROMPT_VALUE, body["input"])

                output = body["text"]["format"]
                self.assertEqual((output["type"], output["strict"]), ("json_schema", True))
                schema = output["schema"]
                self.assertEqual(schema["type"], "object")
                self.assertNotIn("anyOf", schema)
                self.assert_closed_objects(schema)
                abstain, actions = schema["properties"]["decision"]["anyOf"]
                self.assertEqual(abstain["properties"]["kind"]["enum"], ["abstain"])
                self.assertEqual(
                    tuple(option["properties"]["type"]["enum"][0]
                          for option in actions["properties"]["actions"]["items"]["anyOf"]),
                    kinds,
                )
        identity = self.backend.identity()
        self.assertEqual((identity.provider, identity.model), ("openai", _REQUEST_MODEL))
        self.assertNotIn(_KEY, repr(identity))

    def assert_closed_objects(self, schema):
        self.assertNotIn("oneOf", schema)
        self.assertNotIn("propertyNames", schema)
        if schema.get("type") == "object":
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), schema["properties"].keys())
            for child in schema["properties"].values():
                self.assert_closed_objects(child)
        if schema.get("type") == "array":
            self.assert_closed_objects(schema["items"])
        for branch in schema.get("anyOf", ()):
            self.assert_closed_objects(branch)

    def test_abstain_without_allowed_actions(self):
        transport = transport_for(completion({"kind": "abstain"}))
        with patch(_TRANSPORT, return_value=transport):
            actual = NationModelAgent(self.backend).decide({}, context(actions=()))
        self.assertEqual(actual, {"kind": "abstain"})

    def test_refusal_keeps_usage_and_does_not_expose_provider_text(self):
        replies = []
        response = completion(content={"type": "refusal", "refusal": f"{_KEY} {_PROMPT_VALUE}"})
        transport = transport_for(response)
        with patch(_TRANSPORT, return_value=transport):
            with self.assertRaisesRegex(BackendError, "^provider returned refused$") as caught:
                NationModelAgent(self.backend).decide({}, context(), on_reply=replies.append)
        self.assertNotIn(_KEY, str(caught.exception))
        (reply,) = replies
        self.assertEqual((reply.text, reply.input_tokens, reply.output_tokens), ("", 40, 12))
        transport.request.assert_called_once()

    def test_error_status_never_retries_redirects_reads_error_text_or_logs_secrets(self):
        stdout, stderr = StringIO(), StringIO()
        for status in (307, 429, 500, 503):
            with self.subTest(status=status):
                response = Mock()
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                response.status = status
                transport = transport_for(response)
                with patch(_TRANSPORT, return_value=transport) as connection:
                    with redirect_stdout(stdout), redirect_stderr(stderr), self.assertNoLogs():
                        reply = self.generate()
                self.assertEqual((reply.status, reply.text), ("error", ""))
                connection.assert_called_once()
                transport.request.assert_called_once()
                transport.set_debuglevel.assert_called_once_with(0)
                transport.close.assert_called_once()
                response.read1.assert_not_called()
        self.assertEqual((stdout.getvalue(), stderr.getvalue()), ("", ""))

    def test_malformed_envelopes_return_sanitized_errors(self):
        for response in (
            ResponseBody(f"unexpected {_KEY} {_PROMPT_VALUE}".encode()),
            completion({"kind": "abstain"}, status="incomplete", model=_KEY),
            completion(content={"type": "output_text", "text": {}}),
        ):
            transport = transport_for(response)
            with patch(_TRANSPORT, return_value=transport):
                reply = self.generate()
            self.assertEqual((reply.status, reply.text), ("error", ""))
            self.assertNotIn(_KEY, repr(reply))
            transport.request.assert_called_once()

    def test_bad_choices_reach_shared_codec_as_invalid_output(self):
        malformed = [
            "not JSON",
            '{"decision":{"kind":"abstain"},"decision":{"kind":"abstain"}}',
            '{"decision":{"kind":"abstain"},"extra":true}',
            '{"decision":{"kind":"actions","actions":[{"type":"clear_market_offers"}]}}',
            '{"decision":{"kind":"actions","actions":[{"type":"subsidize","settlement_id":1,"gold":-1,"resources":null}]}}',
            '{"decision":{"kind":"actions","actions":[{"type":"subsidize","settlement_id":1,"gold":null,'
            '"resources":[{"resource":"Wood","amount":2},{"resource":"Wood","amount":3}]}]}}',
        ]
        for text in malformed:
            transport = transport_for(completion(content={"type": "output_text", "text": text}))
            with patch(_TRANSPORT, return_value=transport):
                with self.assertRaises(InvalidChoiceError):
                    NationModelAgent(self.backend).decide({}, context())
            transport.request.assert_called_once()

    def test_expired_deadline_does_not_start_a_request(self):
        with patch(_TRANSPORT) as connection:
            reply = self.generate(timeout=-1)
        self.assertEqual(reply.status, "timeout")
        connection.assert_not_called()

    def test_blocked_read_cannot_outlive_the_call_deadline_or_spawn_a_retry(self):
        reading, release = Event(), Event()
        response = completion({"kind": "abstain"})
        original_read = response.read1

        def slow_read(size):
            reading.set()
            if not release.wait(5):
                raise OSError("test read did not get released")
            return original_read(size)

        response.read1 = slow_read
        transport = transport_for(response)
        later = transport_for(completion({"kind": "abstain"}))
        with patch(_TRANSPORT, side_effect=[transport, later]) as connection:
            try:
                started = monotonic()
                reply = self.generate(timeout=0.15)
                elapsed = monotonic() - started
                self.assertTrue(reading.is_set())
                self.assertEqual((reply.status, reply.text), ("timeout", ""))
                self.assertLess(elapsed, 1)
                self.assertEqual(self.generate().status, "timeout")
                connection.assert_called_once()
                transport.request.assert_called_once()
            finally:
                release.set()
                self.backend._pending.result(timeout=3)
            self.assertEqual(self.generate().status, "ok")
            later.request.assert_called_once()

    def test_missing_key_and_close(self):
        self.backend.close()
        with patch(_TRANSPORT) as connection, patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            self.assertEqual(self.generate().status, "error")
            with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
                OpenAIBackend(model=_REQUEST_MODEL)
        connection.assert_not_called()

    def generate(self, *, timeout=2):
        decision = context(timeout=timeout)
        request = DecisionCodec().build_prompt({"test": _PROMPT_VALUE}, decision)
        return self.backend.generate(request, decision.deadline)
