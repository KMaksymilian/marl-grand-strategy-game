"""Train and evaluate parameter-shared IPPO and MAPPO on the Rust environment."""

import argparse
import json
import math
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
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
    algorithm: str = "ippo"
    device: str = "auto"
    rollout_seeds: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if min(self.steps, self.rollout_steps, self.hidden_size) < 1:
            raise ValueError("steps, rollout_steps, and hidden_size must be positive")
        if not math.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("learning_rate must be finite and positive")
        if self.algorithm not in ("ippo", "mappo"):
            raise ValueError("algorithm must be ippo or mappo")
        for seed in (self.seed, self.scenario_seed, *self.rollout_seeds):
            if type(seed) is not int or not 0 <= seed < 2**64:
                raise ValueError("seeds must be unsigned 64-bit integers")


def resolve_device(requested: str) -> torch.device:
    if requested == "auto":
        requested = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        device = torch.device(requested)
    except RuntimeError as error:
        raise ValueError("device must be auto, cpu, cuda, or cuda:N") from error
    if device.type == "cpu" and device.index is None:
        return device
    if device.type != "cuda":
        raise ValueError("device must be auto, cpu, cuda, or cuda:N")
    if not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable. Install a CUDA-enabled PyTorch build or select cpu.")
    if device.index is not None and device.index >= torch.cuda.device_count():
        raise ValueError(f"CUDA device {device.index} is unavailable")
    return torch.device("cuda", torch.cuda.current_device()) if device.index is None else device


def _encoded(environment: SettlementEnvironment, observations: dict[int, Observation]) -> list[tuple[float, ...]]:
    return [environment.encode_observation(observations[agent]) for agent in environment.agent_ids]


def _transform(vector: Tensor) -> Tensor:
    return vector.sign() * vector.abs().log1p()


def _features(environment: SettlementEnvironment, observations: dict[int, Observation], device: torch.device) -> Tensor:
    return _transform(torch.tensor(_encoded(environment, observations), dtype=torch.float32, device=device))


def centralized_features(local: Tensor) -> Tensor:
    """Append the ordered joint observation from the agent's own world."""
    worlds, agents, _ = local.shape
    joint = local.reshape(worlds, 1, -1).expand(-1, agents, -1)
    return torch.cat((local, joint), dim=-1)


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

    def step(self, selected: Sequence[int]) -> tuple[TurnResult, float, dict]:
        agents = self.environment.agent_ids
        choices = dict(zip(agents, selected, strict=True))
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
        record = {
            "event": "turn",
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
        }
        self.previous_metrics = metrics
        self.observations = turn.observations
        return turn, metrics.reward, record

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
    *,
    additional_environments: Sequence[SettlementEnvironment] = (),
) -> dict:
    environments = (environment, *additional_environments)
    world_count = len(environments)
    if len({id(world) for world in environments}) != world_count:
        raise ValueError("each parallel rollout needs its own environment")
    if config.steps % world_count:
        raise ValueError("steps must be divisible by the number of environments")
    device = resolve_device(config.device)
    seeds = config.rollout_seeds or (config.scenario_seed,)

    def reset(lane: int, episode_index: int) -> _Episode:
        return _Episode(environments[lane], seeds[episode_index % len(seeds)])

    episode_indices = list(range(world_count))
    episodes = [reset(lane, index) for lane, index in enumerate(episode_indices)]
    feature_names = environment.feature_names
    agent_count = len(environment.agent_ids)

    def observations() -> tuple[Tensor, Tensor | None]:
        for world in environments:
            if world.feature_names != feature_names or len(world.agent_ids) != agent_count:
                raise ValueError("parallel episodes must share the same features and number of agents")
        encoded = [_encoded(episode.environment, episode.observations) for episode in episodes]
        local = _transform(torch.tensor(encoded, dtype=torch.float32, device=device))
        critic = centralized_features(local).flatten(0, 1) if config.algorithm == "mappo" else None
        return local.flatten(0, 1), critic

    critic_input_size = len(feature_names) * (1 + agent_count) if config.algorithm == "mappo" else None
    with torch.random.fork_rng(devices=[]):
        torch.random.default_generator.manual_seed(config.seed)
        model = ActorCritic(
            len(feature_names), len(ACTION_NAMES), config.hidden_size,
            critic_input_size=critic_input_size,
        ).to(device)
    generator = torch.Generator(device=device).manual_seed(config.seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=config.learning_rate)
    updates = 0
    completed = 0
    _log(log, {
        "event": "start", "mode": "train", "config": asdict(config), "action_names": ACTION_NAMES,
        "device": str(device), "torch_version": str(torch.__version__), "environments": world_count,
    })

    with ThreadPoolExecutor(max_workers=world_count) if world_count > 1 else nullcontext() as workers:
        collect = workers.map if workers is not None else map
        rounds = config.steps // world_count
        for offset in range(0, rounds, config.rollout_steps):
            features, critics, actions, probabilities, values, rewards, terminal = ([] for _ in range(7))
            for round_index in range(offset, min(rounds, offset + config.rollout_steps)):
                local, critic = observations()
                with torch.no_grad():
                    logits, value = model(local, critic)
                    distribution = Categorical(logits=logits)
                    selected = torch.multinomial(distribution.probs, 1, generator=generator).squeeze(-1)
                    probabilities.append(distribution.log_prob(selected))
                choices = selected.reshape(world_count, agent_count).tolist()
                results = collect(_Episode.step, episodes, choices)
                round_rewards = []
                round_dones = []
                for lane, (turn, reward, record) in enumerate(results):
                    episode_index = episode_indices[lane]
                    _log(log, {
                        **record, "step": round_index * world_count + lane + 1, "episode": episode_index + 1,
                        "lane": lane, "scenario_seed": seeds[episode_index % len(seeds)],
                    })
                    round_rewards.append(reward)
                    round_dones.append(turn.episode_ended)
                    if turn.episode_ended:
                        _log(log, {"event": "episode", "episode": episode_index + 1, **episodes[lane].summary()})
                        completed += 1
                        episode_indices[lane] += world_count
                        episodes[lane] = reset(lane, episode_indices[lane])
                features.append(local)
                if critic is not None:
                    critics.append(critic)
                actions.append(selected)
                values.append(value)
                rewards.append(torch.tensor(round_rewards, device=device, dtype=value.dtype).repeat_interleave(agent_count))
                terminal.append(torch.tensor(round_dones, device=device, dtype=torch.bool).repeat_interleave(agent_count))
            with torch.no_grad():
                local, critic = observations()
                bootstrap = model.critic(local if critic is None else critic).squeeze(-1)
            rollout = Rollout(
                torch.stack(features), torch.stack(actions), torch.stack(probabilities),
                torch.stack(values), torch.stack(rewards), torch.stack(terminal), bootstrap,
                torch.stack(critics) if critics else None,
            )
            losses = update_ppo(model, optimizer, rollout, config.ppo, generator=generator)
            updates += 1
            _log(log, {"event": "update", "step": (round_index + 1) * world_count, "update": updates, **losses})

    with checkpoint.open("xb") as target:
        torch.save({
            "version": _CHECKPOINT_VERSION,
            "algorithm": config.algorithm,
            "feature_names": list(feature_names),
            "input_transform": _INPUT_TRANSFORM,
            "action_encoding_version": ACTION_ENCODING_VERSION,
            "action_names": list(ACTION_NAMES),
            "training_config": asdict(config),
            "critic_input_size": critic_input_size,
            "model": model.cpu().state_dict(),
        }, target)
    summary = {"steps": config.steps, "updates": updates, "completed_episodes": completed}
    _log(log, {"event": "finished", **summary})
    return summary


def load_policy(checkpoint: Path, feature_names: tuple[str, ...]) -> ActorCritic:
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    expected = {
        "version": _CHECKPOINT_VERSION,
        "feature_names": list(feature_names),
        "input_transform": _INPUT_TRANSFORM,
        "action_encoding_version": ACTION_ENCODING_VERSION,
        "action_names": list(ACTION_NAMES),
    }
    for key, value in expected.items():
        if saved.get(key) != value:
            raise ValueError(f"incompatible PPO checkpoint {key}")
    if saved.get("algorithm") not in ("ippo", "mappo"):
        raise ValueError("incompatible PPO checkpoint algorithm")
    critic_input_size = saved.get("critic_input_size")
    if saved["algorithm"] == "mappo" and (type(critic_input_size) is not int or critic_input_size < 1):
        raise ValueError("incompatible MAPPO checkpoint critic_input_size")
    model = ActorCritic(
        len(feature_names), len(ACTION_NAMES), saved["training_config"]["hidden_size"],
        critic_input_size=critic_input_size,
    )
    model.load_state_dict(saved["model"])
    return model.eval().requires_grad_(False)


def evaluate(
    environment: SettlementEnvironment, checkpoint: Path, log: TextIO, scenario_seed: int,
    *, device: str = "cpu",
) -> dict:
    target = resolve_device(device)
    episode = _Episode(environment, scenario_seed)
    model = load_policy(checkpoint, environment.feature_names).to(target)
    _log(log, {"event": "start", "mode": "evaluate", "scenario_seed": scenario_seed, "device": str(target)})
    while not environment.episode_ended:
        with torch.inference_mode():
            selected = model.actor(_features(environment, episode.observations, target)).argmax(dim=-1)
        _, _, record = episode.step(selected.tolist())
        _log(log, {**record, "episode": 1, "step": episode.turns})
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
    trainer.add_argument("--algorithm", choices=("ippo", "mappo"), default="ippo")
    trainer.add_argument("--device", default="auto", help="auto, cpu, cuda, or cuda:N")
    trainer.add_argument("--environments", type=int, default=1, help="number of parallel Rust worlds")
    trainer.add_argument("--rollout-seed", type=int, action="append", default=[], help="training seed to cycle; repeatable")
    evaluator = commands.add_parser("evaluate")
    evaluator.add_argument("--device", default="cpu", help="auto, cpu, cuda, or cuda:N")
    args = parser.parse_args()
    if args.checkpoint.resolve() == args.log.resolve():
        parser.error("checkpoint and log must use different paths")
    if args.command == "train" and args.checkpoint.exists():
        parser.error("choose a new path for the checkpoint")
    try:
        resolve_device(args.device)
        if args.command == "train":
            if args.environments < 1 or args.steps % args.environments:
                raise ValueError("--steps must be divisible by the positive --environments count")
            config = TrainingConfig(
                steps=args.steps,
                rollout_steps=args.rollout_steps,
                seed=args.seed,
                scenario_seed=args.scenario_seed,
                algorithm=args.algorithm,
                device=args.device,
                rollout_seeds=tuple(args.rollout_seed),
            )
    except ValueError as error:
        parser.error(str(error))
    args.log.parent.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(1)
    with ExitStack() as stack:
        environment = stack.enter_context(SettlementEnvironment(args.bridge, args.scenario))
        log = stack.enter_context(args.log.open("x", encoding="utf-8"))
        if args.command == "train":
            args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
            parallel = [
                stack.enter_context(SettlementEnvironment(args.bridge, args.scenario))
                for _ in range(args.environments - 1)
            ]
            summary = train(environment, args.checkpoint, log, config, additional_environments=parallel)
        else:
            summary = evaluate(environment, args.checkpoint, log, args.scenario_seed, device=args.device)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
