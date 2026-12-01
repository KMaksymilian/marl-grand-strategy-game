import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

import torch

from marl_env.actor_checkpoint import load_checkpoint_actor, save_checkpoint
from marl_env.model_api import HttpPolicy, PolicyError, load_checkpoint_policy, load_custom_policy
from marl_env.ppo import ActorCritic
from marl_env.ppo_actions import ACTION_NAMES


class FixtureEnvironment:
    feature_names = ("population", "gold")

    def encode_observation(self, observation):
        return observation["population"], observation["gold"]


class CheckpointPolicyTest(unittest.TestCase):
    def test_loads_both_algorithms_and_runs_frozen_local_actor(self):
        environment = FixtureEnvironment()
        model = ActorCritic(2, len(ACTION_NAMES), 4)
        with torch.no_grad():
            for parameter in model.actor.parameters():
                parameter.zero_()
            model.actor[-1].bias[ACTION_NAMES.index("clear_market_offers")] = 1.0
        observations = {9: {"population": 100, "gold": 3}, 4: {"population": 40, "gold": 200}}

        with TemporaryDirectory() as directory:
            for algorithm in ("ippo", "mappo"):
                with self.subTest(algorithm=algorithm):
                    path = Path(directory) / f"{algorithm}.pt"
                    save_checkpoint(
                        path, algorithm=algorithm, feature_names=environment.feature_names,
                        training_config={"hidden_size": 4}, model=model,
                    )
                    payload = torch.load(path, weights_only=True)
                    self.assertEqual(payload["observation_version"], 1)
                    if algorithm == "mappo":
                        # The centralized critic has a different input size.
                        payload["model"]["critic.0.weight"] = torch.zeros(4, 7)
                        payload["critic_input_size"] = 7
                    else:
                        # Legacy IPPO v1 checkpoints use the ordered feature names alone.
                        payload.pop("observation_version")
                    torch.save(payload, path)

                    policy = load_checkpoint_policy(path, environment, expected_algorithm=algorithm)
                    self.assertFalse(policy.actor.training)
                    for parameter in policy.actor.parameters():
                        self.assertEqual(parameter.device.type, "cpu")
                        self.assertFalse(parameter.requires_grad)
                    self.assertEqual(
                        policy.actions_batch(observations),
                        {agent: policy.actions(observation) for agent, observation in observations.items()},
                    )
                    self.assertEqual(policy.actions(observations[9]), [{"type": "clear_market_offers"}])
                    with self.assertRaisesRegex(ValueError, "feature_names"):
                        load_checkpoint_actor(path, ("gold", "population"))
                    other = "mappo" if algorithm == "ippo" else "ippo"
                    with self.assertRaisesRegex(ValueError, "checkpoint algorithm"):
                        load_checkpoint_policy(path, environment, expected_algorithm=other)


class PolicyAdapterTest(unittest.TestCase):
    def test_loads_custom_factory_matching_policy_protocol(self):
        policy = load_custom_policy("marl_env.policies:FixedRulePolicy")
        self.assertTrue(callable(policy.actions))
        with self.assertRaisesRegex(ValueError, "module:factory"):
            load_custom_policy("missing_separator")

    def test_http_request_uses_local_observation_and_env_token(self):
        observation = {"population": 10}
        reply = io.BytesIO(b'{"version":1,"actions":[{"type":"publish_market_offers","offers":[]}]}')
        policy = HttpPolicy("https://example.test/decide", timeout=1.5, token_env="MGS_MODEL_TEST_TOKEN")
        with patch.dict("os.environ", {"MGS_MODEL_TEST_TOKEN": "fixture"}), patch(
            "marl_env.model_api.urlopen", return_value=reply,
        ) as exchange:
            self.assertEqual(policy.actions(observation), [{"type": "publish_market_offers", "offers": []}])
        request = exchange.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture")
        self.assertNotIn("Authorization", request.headers)
        self.assertEqual(json.loads(request.data), {"version": 1, "observation": observation})
        self.assertEqual(exchange.call_args.kwargs["timeout"], 1.5)

    def test_http_transport_and_response_errors_are_reported(self):
        policy = HttpPolicy("https://example.test/decide")
        with patch("marl_env.model_api.urlopen", side_effect=URLError("fixture")):
            with self.assertRaisesRegex(PolicyError, "request failed"):
                policy.actions({})
        with patch("marl_env.model_api.urlopen", return_value=io.BytesIO(b'{"version":1,"actions":[3]}')):
            with self.assertRaisesRegex(PolicyError, "ordered list"):
                policy.actions({})
        with patch("marl_env.model_api.urlopen", return_value=io.BytesIO(b" " * 1_048_577)):
            with self.assertRaisesRegex(PolicyError, "size limit"):
                policy.actions({})
        with patch("marl_env.model_api.urlopen", return_value=io.BytesIO(
            b'{"version":1,"actions":[{"type":"fixture","amount":NaN}]}',
        )):
            with self.assertRaisesRegex(PolicyError, "invalid JSON"):
                policy.actions({})
