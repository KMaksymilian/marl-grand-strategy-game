"""Parameter-shared PPO with local actor inputs and optional central critic inputs."""

import math
from dataclasses import dataclass

import torch
from torch import Tensor, nn
from torch.distributions import Categorical


class ActorCritic(nn.Module):
    """Run the actor on local data and the critic on its configured input."""

    def __init__(
        self, observation_size: int, action_count: int, hidden_size: int = 64,
        *, critic_input_size: int | None = None,
    ):
        super().__init__()
        self.actor = build_actor(observation_size, action_count, hidden_size)
        value_size = observation_size if critic_input_size is None else critic_input_size
        self.critic = self._network(value_size, hidden_size, 1, 1.0)

    @staticmethod
    def _network(inputs: int, hidden: int, outputs: int, output_gain: float) -> nn.Sequential:
        first = nn.Linear(inputs, hidden)
        second = nn.Linear(hidden, hidden)
        output = nn.Linear(hidden, outputs)
        for layer, gain in ((first, math.sqrt(2)), (second, math.sqrt(2)), (output, output_gain)):
            nn.init.orthogonal_(layer.weight, gain)
            nn.init.zeros_(layer.bias)
        return nn.Sequential(first, nn.Tanh(), second, nn.Tanh(), output)

    def forward(self, features: Tensor, critic_features: Tensor | None = None) -> tuple[Tensor, Tensor]:
        critic_input = features if critic_features is None else critic_features
        return self.actor(features), self.critic(critic_input).squeeze(-1)


def build_actor(observation_size: int, action_count: int, hidden_size: int = 64) -> nn.Sequential:
    return ActorCritic._network(observation_size, hidden_size, action_count, 0.01)


@dataclass(frozen=True)
class Rollout:
    """Samples in turn-major order, with a separate column for each agent timeline."""

    features: Tensor           # [turns, settlements, observation_size]
    actions: Tensor            # [turns, settlements]
    old_log_probs: Tensor
    values: Tensor
    rewards: Tensor
    dones: Tensor              # True when the transition ends an episode
    bootstrap_values: Tensor   # [settlements], ignored for a terminal final step
    critic_features: Tensor | None = None


@dataclass(frozen=True)
class PPOConfig:
    gamma: float = 0.99
    gae_lambda: float = 0.95
    clip_ratio: float = 0.2
    entropy_coef: float = 0.01
    value_coef: float = 0.5
    max_grad_norm: float = 0.5
    epochs: int = 4
    minibatch_size: int = 64

    def __post_init__(self) -> None:
        if not (0 <= self.gamma <= 1 and 0 <= self.gae_lambda <= 1):
            raise ValueError("gamma and gae_lambda must be between zero and one")
        if not 0 < self.clip_ratio < 1:
            raise ValueError("clip_ratio must be between zero and one")
        if (
            not all(math.isfinite(value) for value in (self.entropy_coef, self.value_coef, self.max_grad_norm))
            or min(self.entropy_coef, self.value_coef) < 0
            or self.max_grad_norm <= 0
        ):
            raise ValueError("loss weights must be nonnegative and max_grad_norm must be positive")
        if self.epochs < 1 or self.minibatch_size < 1:
            raise ValueError("epochs and minibatch_size must be positive")


@torch.no_grad()
def generalized_advantages(rollout: Rollout, config: PPOConfig) -> Tensor:
    """Estimate advantages along each settlement's timeline before flattening."""
    advantages = torch.empty_like(rollout.values)
    remaining = torch.zeros_like(rollout.bootstrap_values)
    next_values = rollout.bootstrap_values
    for turn in reversed(range(rollout.values.shape[0])):
        continuing = (~rollout.dones[turn].bool()).to(rollout.values.dtype)
        values = rollout.values[turn]
        delta = rollout.rewards[turn] + config.gamma * next_values * continuing - values
        remaining = delta + config.gamma * config.gae_lambda * continuing * remaining
        advantages[turn] = remaining
        next_values = values
    return advantages


def update_ppo(
    model: ActorCritic,
    optimizer: torch.optim.Optimizer,
    rollout: Rollout,
    config: PPOConfig = PPOConfig(),
    *,
    generator: torch.Generator | None = None,
) -> dict[str, float]:
    """Optimize clipped policy ratios against the fixed rollout policy."""
    shape = rollout.features.shape
    if len(shape) != 3 or min(shape) == 0:
        raise ValueError("rollout features must have nonempty [turn, settlement, feature] dimensions")
    for name in ("actions", "old_log_probs", "values", "rewards", "dones"):
        if getattr(rollout, name).shape != shape[:2]:
            raise ValueError(f"{name} must have [turn, settlement] dimensions")
    if rollout.bootstrap_values.shape != shape[1:2]:
        raise ValueError("bootstrap_values must have one value per settlement")
    critic_features = rollout.critic_features
    if critic_features is not None:
        if critic_features.ndim != 3 or critic_features.shape[:2] != shape[:2]:
            raise ValueError("critic_features must have [turn, settlement, feature] dimensions")
        critic_features = critic_features.detach().flatten(0, 1)

    advantages = generalized_advantages(rollout, config).flatten()
    targets = advantages + rollout.values.detach().flatten()
    standard_deviation = advantages.std(unbiased=False)
    advantages = (advantages - advantages.mean()) / (standard_deviation + 1e-8)
    features = rollout.features.detach().flatten(0, 1)
    actions = rollout.actions.flatten()
    old_log_probs = rollout.old_log_probs.detach().flatten()
    count = len(actions)
    metric_names = ("policy_loss", "value_loss", "entropy", "approx_kl", "clip_fraction")
    totals = torch.zeros(len(metric_names), device=features.device)

    for _ in range(config.epochs):
        order = torch.randperm(count, device=features.device, generator=generator)
        for indices in order.split(config.minibatch_size):
            critic_batch = None if critic_features is None else critic_features[indices]
            logits, values = model(features[indices], critic_batch)
            distribution = Categorical(logits=logits)
            log_ratio = distribution.log_prob(actions[indices]) - old_log_probs[indices]
            ratio = log_ratio.exp()
            advantage = advantages[indices]
            clipped_ratio = ratio.clamp(1 - config.clip_ratio, 1 + config.clip_ratio)
            policy_loss = -torch.minimum(ratio * advantage, clipped_ratio * advantage).mean()
            value_loss = nn.functional.mse_loss(values, targets[indices])
            entropy = distribution.entropy().mean()
            loss = policy_loss + config.value_coef * value_loss - config.entropy_coef * entropy

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), config.max_grad_norm, error_if_nonfinite=True)
            optimizer.step()

            with torch.no_grad():
                approx_kl = (ratio - 1 - log_ratio).mean()
                clip_fraction = ((ratio - 1).abs() > config.clip_ratio).float().mean()
                totals += len(indices) * torch.stack((policy_loss, value_loss, entropy, approx_kl, clip_fraction))

    return dict(zip(metric_names, (totals / (count * config.epochs)).tolist(), strict=True))
