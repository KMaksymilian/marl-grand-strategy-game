"""Local-observation policy interfaces for checkpoints, plugins, and HTTP APIs."""

import importlib
import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .environment import Action, Observation
from .policy import SettlementPolicy

if TYPE_CHECKING:
    from torch import nn

    from .environment import SettlementEnvironment

POLICY_API_VERSION = 1
_MAX_RESPONSE_BYTES = 1_048_576


class PolicyError(RuntimeError):
    """A policy endpoint could not produce a valid response."""


def _finite_number(encoded: str) -> float:
    value = float(encoded)
    if not math.isfinite(value):
        raise ValueError("non-finite policy response number")
    return value


class CheckpointPolicy:
    """Run a frozen actor on independent local observations."""

    def __init__(self, actor: "nn.Module", environment: "SettlementEnvironment"):
        self.actor = actor
        self._environment = environment
        self._feature_names = environment.feature_names

    def actions(self, observation: Observation) -> list[Action]:
        return self.actions_batch({0: observation})[0]

    def actions_batch(self, observations: Mapping[int, Observation]) -> dict[int, list[Action]]:
        import torch

        from .actor_checkpoint import transform_features
        from .ppo_actions import decode_action

        if not observations:
            return {}
        if self._environment.feature_names != self._feature_names:
            raise ValueError("observation features changed after loading the checkpoint")
        local = torch.tensor(
            [self._environment.encode_observation(observation) for observation in observations.values()],
            dtype=torch.float32,
            device=next(self.actor.parameters()).device,
        )
        with torch.inference_mode():
            choices = self.actor(transform_features(local)).argmax(dim=-1).tolist()
        return {
            agent: decode_action(choice, observation)
            for (agent, observation), choice in zip(observations.items(), choices, strict=True)
        }


def load_checkpoint_policy(
    checkpoint: Path, environment: "SettlementEnvironment", *, device: str = "cpu",
    expected_algorithm: str | None = None,
) -> CheckpointPolicy:
    """Load a frozen IPPO or MAPPO actor after the environment resets."""
    from .actor_checkpoint import load_checkpoint_actor

    if not environment.feature_names:
        raise ValueError("reset the environment before loading a checkpoint policy")
    actor = load_checkpoint_actor(
        checkpoint, environment.feature_names, device=device, expected_algorithm=expected_algorithm,
    )
    return CheckpointPolicy(actor, environment)


def load_custom_policy(
    factory_path: str, options: Mapping[str, Any] | None = None,
) -> SettlementPolicy:
    """Load a trusted 'module:factory' implementing SettlementPolicy."""
    module, separator, name = factory_path.partition(":")
    if not separator or not module or not name:
        raise ValueError("policy factory must use 'module:factory' notation")
    factory = getattr(importlib.import_module(module), name)
    policy = factory(**(options or {}))
    if not callable(getattr(policy, "actions", None)):
        raise TypeError("policy factory must return an object with an actions method")
    return policy


@dataclass(frozen=True)
class HttpPolicy:
    """Call a versioned JSON endpoint with one settlement's observation."""

    url: str
    timeout: float = 5.0
    token_env: str | None = None

    def __post_init__(self) -> None:
        endpoint = urlsplit(self.url)
        if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username is not None:
            raise ValueError("policy endpoint must be an HTTP(S) URL without embedded credentials")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("policy timeout must be finite and positive")

    def actions(self, observation: Observation) -> list[Action]:
        payload = json.dumps({
            "version": POLICY_API_VERSION,
            "observation": dict(observation),
        }, allow_nan=False).encode("utf-8")
        request = Request(self.url, data=payload, headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        if self.token_env is not None:
            token = os.environ.get(self.token_env)
            if not token:
                raise PolicyError(f"policy token environment variable {self.token_env} is empty")
            request.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (OSError, HTTPException) as error:
            raise PolicyError(f"policy request failed ({type(error).__name__})") from None
        if len(body) > _MAX_RESPONSE_BYTES:
            raise PolicyError("policy response exceeds the size limit")
        try:
            reply = json.loads(body, parse_float=_finite_number, parse_constant=_finite_number)
        except (ValueError, RecursionError):
            raise PolicyError("policy endpoint returned invalid JSON") from None
        version = reply.get("version") if isinstance(reply, dict) else None
        if type(version) is not int or version != POLICY_API_VERSION:
            raise PolicyError("unsupported policy response version")
        actions = reply.get("actions")
        if not isinstance(actions, list) or not all(isinstance(action, dict) for action in actions):
            raise PolicyError("policy response must contain an ordered list of action objects")
        return actions
