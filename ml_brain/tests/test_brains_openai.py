"""Exercise OpenAI Responses request and response handling without network or credentials."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from threading import Event
from time import monotonic
import unittest
from unittest.mock import Mock, patch

from ml_brain import DecisionContext, NationModelAgent, SettlementModelAgent
from ml_brain.policies.agents import BackendError
from ml_brain.backends.openai import OpenAIBackend
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError


_KEY = "sk-test-authorization-sentinel"
_PROMPT_VALUE = "private-observation-sentinel"
_REQUEST_MODEL = "gpt-5.4-mini"
_EFFECTIVE_MODEL = "gpt-5.4-mini-2026-03-17"
_TRANSPORT = "ml_brain.backends.openai.HTTPSConnection"


class ResponseBody(BytesIO):
    def __init__(self, value, *, status=200):
        """Expose a byte stream with the supplied HTTP status for the transport fixture."""
        super().__init__(value)
        self.status = status


def completion(choice=None, *, content=None, status="completed", model=_EFFECTIVE_MODEL):
    """Build a Responses API fixture with a decision payload and fixed token counts."""
    if content is None:
        content = {"type": "output_text", "text": json.dumps({"decision": choice})}
    return ResponseBody(json.dumps({
        "object": "response",
        "status": status,
        "model": model,
        "usage": {"input_tokens": 40, "output_tokens": 12, "total_tokens": 52,
                  "input_tokens_details": {"cached_tokens": 8}},
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "role": "assistant", "status": "completed", "content": [content]},
        ],
    }).encode())


def transport_for(response):
    """Create a mock HTTPS connection that returns the supplied response."""
    connection = Mock()
    connection.getresponse.return_value = response
    return connection


def context(role="nation", actions=("subsidize",), *, timeout=2):
    """Build a role-specific decision context with a deadline relative to the monotonic clock."""
    return DecisionContext(0, 0, role, actions, 12, monotonic() + timeout)


class OpenAIBackendTest(unittest.TestCase):
    def setUp(self):
        """Configure a fixture API key and a backend that closes during cleanup."""
        env = patch.dict(os.environ, {"OPENAI_API_KEY": _KEY})
        env.start()
        self.addCleanup(env.stop)
        self.backend = OpenAIBackend(model=_REQUEST_MODEL, max_output_tokens=128)
        self.addCleanup(self.backend.close)

    def test_v3_subsidy_maps_and_empty_market_packets_round_trip(self):
        cases = [
            (
                NationModelAgent(self.backend), "nation",
                {"turn": 0, "nation_id": 0, "treasury": 1, "stock": {"Wood": 3},
                 "settlements": [{"settlement_id": 1, "gold": 0, "free_capacity": 3}]},
                {"subsidize": None, "actions": {"subsidize": [[
                    {"name": "settlement_id", "values": [1]}, {"name": "gold", "min": 0, "max": 1},
                    {"name": "resource", "values": ["Wood"]}, {"name": "amount", "min": 1, "max": 3},
                ]]}},
                {"type": "subsidize", "settlement_id": 1, "gold": 1,
                 "resources": [{"resource": "Wood", "amount": 2}]},
                {"type": "subsidize", "settlement_id": 1, "gold": 1, "resources": {"Wood": 2}},
            ),
            (
                SettlementModelAgent(self.backend), "settlement",
                {"turn": 0, "settlement_id": 0, "territory": [], "buildings": [], "building_types": [],
                 "projects": [], "next_project_id": 1},
                {"construct": [], "construction_limits": {}, "actions": {"publish_market_offers": [[]]}},
                {"type": "publish_market_offers", "offers": []},
                {"type": "publish_market_offers", "offers": []},
            ),
        ]
        for agent, role, observation, candidates, selection, expected in cases:
            with self.subTest(role=role), patch(
                _TRANSPORT, return_value=transport_for(completion({"kind": "selections", "selections": [selection]})),
            ):
                ctx = DecisionContext(
                    0, 0, role, tuple(candidates["actions"]), 12, monotonic() + 2,
                    candidates=candidates, decision_contract_version=3,
                )
                self.assertEqual(agent.decide(observation, ctx), {"kind": "actions", "actions": [expected]})

    def test_strict_role_schema_and_real_facades_share_the_codec(self):
        """Verify that both role facades use the shared codec with a strict role-specific response schema."""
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
                self.assertEqual(reply.calls[0].cached_tokens, 8)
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
        """Verify that every object schema is closed and uses only supported constraints."""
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
        """Verify that a role with no allowed actions can abstain."""
        transport = transport_for(completion({"kind": "abstain"}))
        with patch(_TRANSPORT, return_value=transport):
            actual = NationModelAgent(self.backend).decide({}, context(actions=()))
        self.assertEqual(actual, {"kind": "abstain"})

    def test_refusal_keeps_usage_and_does_not_expose_provider_text(self):
        """Verify that a provider refusal retains usage metrics and conceals the raw refusal text."""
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
        """Verify that HTTP errors avoid retries, redirects, body reads and secret logging."""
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
        """Verify that malformed Responses envelopes produce sanitized errors."""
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
        """Verify that invalid decisions reach the shared codec and are rejected."""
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
        """Verify that an expired deadline prevents the backend from opening a connection."""
        with patch(_TRANSPORT) as connection:
            reply = self.generate(timeout=-1)
        self.assertEqual(reply.status, "timeout")
        connection.assert_not_called()

    def test_blocked_read_cannot_outlive_the_call_deadline_or_spawn_a_retry(self):
        """Verify that a blocked read is bounded by the call deadline and never triggers a retry."""
        reading, release = Event(), Event()
        response = completion({"kind": "abstain"})
        original_read = response.read1

        def slow_read(size):
            """Signal that the HTTP body read started and wait for the test to release it."""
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
        """Verify that missing credentials and closing the backend are handled as expected."""
        self.backend.close()
        with patch(_TRANSPORT) as connection, patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            self.assertEqual(self.generate().status, "error")
            with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
                OpenAIBackend(model=_REQUEST_MODEL)
        connection.assert_not_called()

    def generate(self, *, timeout=2):
        """Request a model reply from the configured backend using the fixture context."""
        decision = context(timeout=timeout)
        request = DecisionCodec().build_prompt({"test": _PROMPT_VALUE}, decision)
        return self.backend.generate(request, decision.deadline)
