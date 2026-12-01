import io
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from marl_env.llm_policy import LlmPolicy


_ENDPOINT = "https://example.test/v1/chat/completions"


def _completion(content, *, finish_reason="stop", usage=None):
    return io.BytesIO(json.dumps({
        "choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
        "usage": usage,
    }).encode("utf-8"))


class LlmPolicyTest(unittest.TestCase):
    def test_sends_local_observation_and_measures_usage(self):
        policy = LlmPolicy(
            _ENDPOINT, "fixture-model", token_env="TEST_LLM_TOKEN", timeout=2.5,
            input_cost_per_million=2, output_cost_per_million=6,
        )
        observation = {"settlement_id": 25, "population": 100}
        actions = [{"type": "demolish", "building_id": 999_999}]
        with patch.dict("os.environ", {"TEST_LLM_TOKEN": "fixture"}), patch(
            "marl_env.llm_policy.urlopen", return_value=_completion(
                json.dumps({"actions": actions}),
                usage={"prompt_tokens": 400, "completion_tokens": 50},
            ),
        ) as exchange:
            self.assertEqual(policy.actions(observation), actions)
        request = exchange.call_args.args[0]
        self.assertEqual(request.full_url, _ENDPOINT)
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture")
        self.assertNotIn("Authorization", request.headers)
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "fixture-model")
        self.assertEqual(json.loads(payload["messages"][1]["content"]), observation)
        self.assertEqual(exchange.call_args.kwargs["timeout"], 2.5)
        event, = policy.drain_usage()
        self.assertEqual(event["status"], "ok")
        self.assertEqual(event["input_tokens"], 400)
        self.assertEqual(event["output_tokens"], 50)
        self.assertAlmostEqual(event["cost"], 0.0011)
        self.assertTrue(event["request_made"])
        self.assertGreaterEqual(event["latency_seconds"], 0)
        self.assertEqual(policy.drain_usage(), [])

    def test_errors_are_classified_and_consume_the_call_budget(self):
        policy = LlmPolicy(_ENDPOINT, "fixture-model", max_calls=2)
        malformed = _completion('{"actions":[{"type":"demolish","building_id":true}]}',
                                usage={"prompt_tokens": 8, "completion_tokens": 2})
        with patch("marl_env.llm_policy.urlopen", side_effect=[URLError("timeout"), malformed]) as exchange:
            self.assertEqual(policy.actions({}), [])
            self.assertEqual(policy.actions({}), [])
            self.assertEqual(policy.actions({}), [])
        self.assertEqual(exchange.call_count, 2)
        first, second, third = policy.drain_usage()
        self.assertEqual(first["status"], "api_error")
        self.assertIsNone(first["input_tokens"])
        self.assertEqual(second["status"], "invalid_response")
        self.assertEqual(second["input_tokens"], 8)
        self.assertIsNone(second["cost"])
        self.assertEqual(third["status"], "budget_exhausted")
        self.assertFalse(third["request_made"])

    def test_malformed_commands_are_distinct_from_domain_rejections(self):
        policy = LlmPolicy(_ENDPOINT, "fixture-model")
        invalid = (
            {"type": "unknown"},
            {"type": "set_building_workers", "building_id": 1, "workers": 2**32},
            {"type": "set_storage_order", "order": ["Gold"]},
            {"type": "construct", "building_type": "Farm", "position": {"x": 1}},
            {"type": "order_caravan", "receiver_id": 5, "offers": [{
                "resource": "Wood", "side": "buy", "units": -1, "price_per_unit": 1,
            }]},
            {"type": "clear_market_offers", "extra": 0},
        )
        for action in invalid:
            with self.subTest(action=action), patch(
                "marl_env.llm_policy.urlopen",
                return_value=_completion(json.dumps({"actions": [action]})),
            ):
                self.assertEqual(policy.actions({}), [])
                self.assertEqual(policy.drain_usage()[0]["status"], "invalid_response")
        valid_shape = {"type": "construct", "building_type": "unknown", "position": {"x": -1, "y": -4}}
        with patch(
            "marl_env.llm_policy.urlopen",
            return_value=_completion(json.dumps({"actions": [valid_shape]})),
        ):
            self.assertEqual(policy.actions({}), [valid_shape])
            self.assertEqual(policy.drain_usage()[0]["status"], "ok")

    def test_truncated_reply_and_missing_token(self):
        unconfigured = LlmPolicy(_ENDPOINT, "fixture-model", token_env="TEST_LLM_TOKEN")
        with patch.dict("os.environ", {}, clear=True), patch("marl_env.llm_policy.urlopen") as exchange:
            self.assertEqual(unconfigured.actions({}), [])
            exchange.assert_not_called()
        event, = unconfigured.drain_usage()
        self.assertEqual(event["status"], "api_error")
        self.assertFalse(event["request_made"])

        policy = LlmPolicy(_ENDPOINT, "fixture-model")
        with patch(
            "marl_env.llm_policy.urlopen", return_value=_completion('{"actions":[]}', finish_reason="length"),
        ):
            self.assertEqual(policy.actions({}), [])
        self.assertEqual(policy.drain_usage()[0]["status"], "invalid_response")
