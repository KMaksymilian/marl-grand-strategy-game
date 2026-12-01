"""Versioned PPO checkpoint storage and frozen local actor inference."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import torch
from torch import Tensor, nn

from .ppo import build_actor
from .ppo_actions import ACTION_ENCODING_VERSION, ACTION_NAMES

CHECKPOINT_VERSION = 1
OBSERVATION_VERSION = 1
INPUT_TRANSFORM = "signed_log1p_v1"
_ALGORITHMS = ("ippo", "mappo")


def transform_features(features: Tensor) -> Tensor:
    """Apply the same input transform in training and evaluation."""
    return features.sign() * features.abs().log1p()


def _schema(feature_names: Sequence[str]) -> dict[str, Any]:
    return {
        "version": CHECKPOINT_VERSION,
        "feature_names": list(feature_names),
        "input_transform": INPUT_TRANSFORM,
        "action_encoding_version": ACTION_ENCODING_VERSION,
        "action_names": list(ACTION_NAMES),
    }


def save_checkpoint(
    checkpoint: Path,
    *,
    algorithm: str,
    feature_names: Sequence[str],
    training_config: Mapping[str, Any],
    model: nn.Module,
    critic_input_size: int | None = None,
) -> None:
    """Persist metadata and portable tensors in a new checkpoint file."""
    if algorithm not in _ALGORITHMS:
        raise ValueError("checkpoint algorithm must be ippo or mappo")
    payload = {
        **_schema(feature_names),
        "algorithm": algorithm,
        "observation_version": OBSERVATION_VERSION,
        "training_config": dict(training_config),
        "model": {name: tensor.detach().cpu() for name, tensor in model.state_dict().items()},
    }
    if critic_input_size is not None:
        payload["critic_input_size"] = critic_input_size
    target = checkpoint.open("xb")
    try:
        with target:
            torch.save(payload, target)
    except BaseException:
        checkpoint.unlink(missing_ok=True)
        raise


def read_checkpoint(
    checkpoint: Path, feature_names: Sequence[str], *, expected_algorithm: str | None = None,
) -> dict[str, Any]:
    """Read portable weights and verify the feature and action schema."""
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    if not isinstance(saved, dict) or saved.get("algorithm") not in _ALGORITHMS:
        raise ValueError("checkpoint algorithm must be ippo or mappo")
    if expected_algorithm is not None and saved["algorithm"] != expected_algorithm:
        raise ValueError(f"checkpoint algorithm is {saved['algorithm']}, expected {expected_algorithm}")
    for key, value in _schema(feature_names).items():
        if saved.get(key) != value:
            raise ValueError(f"incompatible PPO checkpoint {key}")
    if saved.get("observation_version", OBSERVATION_VERSION) != OBSERVATION_VERSION:
        raise ValueError("incompatible PPO checkpoint observation_version")

    config = saved.get("training_config")
    hidden = config.get("hidden_size") if isinstance(config, dict) else None
    weights = saved.get("model")
    if type(hidden) is not int or hidden < 1 or not isinstance(weights, dict):
        raise ValueError("checkpoint must contain actor architecture and weights")
    return saved


def load_checkpoint_actor(
    checkpoint: Path, feature_names: Sequence[str], *, device: str | torch.device = "cpu",
    expected_algorithm: str | None = None,
) -> nn.Module:
    """Load only the actor weights. Training-only critic inputs are unnecessary."""
    saved = read_checkpoint(checkpoint, feature_names, expected_algorithm=expected_algorithm)
    hidden = saved["training_config"]["hidden_size"]
    with torch.random.fork_rng(devices=[]):
        actor = build_actor(len(feature_names), len(ACTION_NAMES), hidden)
    actor.load_state_dict({
        name.removeprefix("actor."): value
        for name, value in saved["model"].items()
        if isinstance(name, str) and name.startswith("actor.")
    })
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    return actor.to(device).eval().requires_grad_(False)
