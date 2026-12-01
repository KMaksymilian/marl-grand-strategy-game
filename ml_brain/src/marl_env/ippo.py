"""Train and evaluate a parameter-shared IPPO policy on the Rust environment."""

import argparse
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TextIO

import torch
from torch import Tensor
from torch.distributions import Categorical

from .environment import Observation, SettlementEnvironment, TurnResult
from .metrics import shrinking_basket_warnings, summarize_turn
from .ppo import ActorCritic, PPOConfig, Rollout, update_ppo
from .ppo_actions import ACTION_ENCODING_VERSION, ACTION_NAMES, decode_action


_CHECKPOINT_VERSION = 1
_INPUT_TRANSFORM = "signed_log1p_v1"


@dataclass(frozen=True)
class TrainingConfig:
    steps: int = 1024
    rollout_steps: int = 128
    learning_rate: float = 0.0003
    hidden_size: int = 64
    seed: int = 11
    scenario_seed: int = 2026
    ppo: PPOConfig = field(default_factory=PPOConfig)

    def __post_init__(self) -> None:
        if min(self.steps, self.rollout_steps, self.hidden_size) < 1:
            raise ValueError("steps, rollout_steps, and hidden_size must be positive")
        if not math.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("learning_rate must be finite and positive")
        for seed in (self.seed, self.scenario_seed):
            if not 0 <= seed < 2**64:
                raise ValueError("seeds must be unsigned 64-bit integers")


def _features(environment: SettlementEnvironment, observations: dict[int, Observation]) -> Tensor:
    vector = torch.tensor(
        [environment.encode_observation(observations[agent]) for agent in environment.agent_ids],
        dtype=torch.float32,
    )
    return vector.sign() * vector.abs().log1p()


def _log(stream: TextIO, record: dict) -> None:
    stream.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")


class _Episode:
    def __init__(self, environment: SettlementEnvironment, seed: int):
        self.environment = environment
        self.initial = self.observations = environment.reset(seed)
        self.previous_metrics = None
        self.turns = 0
        self.reward_sum = 0.0
        self.fixed_basket_sum = 0.0
        self.market_trade_units = Counter()
        self.rejection_reasons = Counter()
        self.shrinking_basket_warnings = 0

    def step(self, selected: Tensor, log: TextIO, episode: int, step: int) -> tuple[TurnResult, float]:
        agents = self.environment.agent_ids
        choices = dict(zip(agents, selected.tolist(), strict=True))
        actions = {agent: decode_action(index, self.observations[agent]) for agent, index in choices.items()}
        turn = self.environment.step(actions)
        metrics = summarize_turn(self.initial, self.observations, turn.observations, turn.outcomes)
        warnings = () if self.previous_metrics is None else shrinking_basket_warnings(self.previous_metrics, metrics)
        fixed_basket = sum(row.fixed_basket_fulfillment for row in metrics.settlements.values()) / len(agents)
        self.turns += 1
        self.reward_sum += metrics.reward
        self.fixed_basket_sum += fixed_basket
        self.shrinking_basket_warnings += len(warnings)
        for row in metrics.settlements.values():
            self.market_trade_units.update(row.market_trade_units)
        for outcomes in turn.outcomes.values():
            for result in outcomes:
                outcome = result["outcome"]
                if outcome["status"] == "rejected":
                    self.rejection_reasons[outcome["error"]["reason"]] += 1
        _log(log, {
            "event": "turn",
            "step": step,
            "episode": episode,
            "turn": turn.turn,
            "reward": metrics.reward,
            "fixed_basket_fulfillment": fixed_basket,
            "population": {agent: obs["population"] for agent, obs in turn.observations.items()},
            "shrinking_basket_warnings": warnings,
            "actions": {agent: ACTION_NAMES[index] for agent, index in choices.items()},
            "commands": actions,
            "outcomes": turn.outcomes,
            "attempted_actions": turn.attempted_actions,
            "rejected_actions": turn.rejected_actions,
        })
        self.previous_metrics = metrics
        self.observations = turn.observations
        return turn, metrics.reward

    def summary(self) -> dict:
        attempted = self.environment.attempted_actions
        rejected = self.environment.rejected_actions
        return {
            "turns": self.turns,
            "mean_reward": self.reward_sum / self.turns,
            "mean_fixed_basket_fulfillment": self.fixed_basket_sum / self.turns,
            "market_trade_units": dict(self.market_trade_units),
            "population": {agent: obs["population"] for agent, obs in self.observations.items()},
            "attempted_actions": attempted,
            "rejected_actions": rejected,
            "rejection_rate": rejected / attempted if attempted else None,
            "rejection_reasons": dict(self.rejection_reasons),
            "shrinking_basket_warnings": self.shrinking_basket_warnings,
        }


def train(
    environment: SettlementEnvironment,
    checkpoint: Path,
    log: TextIO,
    config: TrainingConfig,
) -> dict:
    episode = _Episode(environment, config.scenario_seed)
    feature_names = environment.feature_names
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(config.seed)
        model = ActorCritic(len(feature_names), len(ACTION_NAMES), config.hidden_size)
    generator = torch.Generator(device="cpu").manual_seed(config.seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=config.learning_rate)
    episode_number = 1
    updates = 0
    _log(log, {"event": "start", "mode": "train", "config": asdict(config), "action_names": ACTION_NAMES})

    for offset in range(0, config.steps, config.rollout_steps):
        features, actions, probabilities, values, rewards, terminal = ([] for _ in range(6))
        for step in range(offset + 1, min(config.steps, offset + config.rollout_steps) + 1):
            local = _features(environment, episode.observations)
            with torch.no_grad():
                logits, value = model(local)
                distribution = Categorical(logits=logits)
                selected = torch.multinomial(distribution.probs, 1, generator=generator).squeeze(-1)
            turn, reward = episode.step(selected, log, episode_number, step)
            features.append(local)
            actions.append(selected)
            probabilities.append(distribution.log_prob(selected))
            values.append(value)
            rewards.append(torch.full_like(value, reward))
            terminal.append(torch.full_like(selected, turn.episode_ended, dtype=torch.bool))
            if turn.episode_ended:
                _log(log, {"event": "episode", "episode": episode_number, **episode.summary()})
                episode_number += 1
                episode = _Episode(environment, config.scenario_seed)
        with torch.no_grad():
            _, bootstrap = model(_features(environment, episode.observations))
        rollout = Rollout(
            torch.stack(features),
            torch.stack(actions),
            torch.stack(probabilities),
            torch.stack(values),
            torch.stack(rewards),
            torch.stack(terminal),
            bootstrap,
        )
        losses = update_ppo(model, optimizer, rollout, config.ppo, generator=generator)
        updates += 1
        _log(log, {"event": "update", "step": step, "update": updates, **losses})

    with checkpoint.open("xb") as target:
        torch.save({
            "version": _CHECKPOINT_VERSION,
            "algorithm": "ippo",
            "feature_names": list(feature_names),
            "input_transform": _INPUT_TRANSFORM,
            "action_encoding_version": ACTION_ENCODING_VERSION,
            "action_names": list(ACTION_NAMES),
            "training_config": asdict(config),
            "model": model.state_dict(),
        }, target)
    summary = {"steps": config.steps, "updates": updates, "completed_episodes": episode_number - 1}
    _log(log, {"event": "finished", **summary})
    return summary


def load_policy(checkpoint: Path, feature_names: tuple[str, ...]) -> ActorCritic:
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    expected = {
        "version": _CHECKPOINT_VERSION,
        "algorithm": "ippo",
        "feature_names": list(feature_names),
        "input_transform": _INPUT_TRANSFORM,
        "action_encoding_version": ACTION_ENCODING_VERSION,
        "action_names": list(ACTION_NAMES),
    }
    for key, value in expected.items():
        if saved.get(key) != value:
            raise ValueError(f"incompatible IPPO checkpoint {key}")
    model = ActorCritic(len(feature_names), len(ACTION_NAMES), saved["training_config"]["hidden_size"])
    model.load_state_dict(saved["model"])
    return model.eval().requires_grad_(False)


def evaluate(
    environment: SettlementEnvironment, checkpoint: Path, log: TextIO, scenario_seed: int,
) -> dict:
    episode = _Episode(environment, scenario_seed)
    model = load_policy(checkpoint, environment.feature_names)
    _log(log, {"event": "start", "mode": "evaluate", "scenario_seed": scenario_seed})
    while not environment.episode_ended:
        with torch.inference_mode():
            selected = model.actor(_features(environment, episode.observations)).argmax(dim=-1)
        episode.step(selected, log, 1, episode.turns + 1)
    summary = episode.summary()
    _log(log, {"event": "episode", "episode": 1, **summary})
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/ippo-pilot.toml"))
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--scenario-seed", type=int, default=2026)
    commands = parser.add_subparsers(dest="command", required=True)
    trainer = commands.add_parser("train")
    trainer.add_argument("--steps", type=int, default=1024)
    trainer.add_argument("--rollout-steps", type=int, default=128)
    trainer.add_argument("--seed", type=int, default=11)
    commands.add_parser("evaluate")
    args = parser.parse_args()
    if args.checkpoint.resolve() == args.log.resolve():
        parser.error("checkpoint and log must use different paths")
    if args.command == "train" and args.checkpoint.exists():
        parser.error("choose a new path for the checkpoint")
    args.log.parent.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(1)
    with SettlementEnvironment(args.bridge, args.scenario) as environment, args.log.open("x", encoding="utf-8") as log:
        if args.command == "train":
            args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
            summary = train(environment, args.checkpoint, log, TrainingConfig(
                steps=args.steps,
                rollout_steps=args.rollout_steps,
                seed=args.seed,
                scenario_seed=args.scenario_seed,
            ))
        else:
            summary = evaluate(environment, args.checkpoint, log, args.scenario_seed)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
