"""Train and evaluate parameter-shared IPPO and MAPPO on the Rust environment."""

import argparse
import json
import math
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TextIO

import torch
from torch import Tensor
from torch.distributions import Categorical

from .actor_checkpoint import load_checkpoint_actor, read_checkpoint, save_checkpoint, transform_features
from .environment import Observation, SettlementEnvironment, TurnResult
from .episode import Episode
from .ppo import ActorCritic, PPOConfig, Rollout, update_ppo
from .ppo_actions import ACTION_NAMES, decode_action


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


def _features(environment: SettlementEnvironment, observations: dict[int, Observation], device: torch.device) -> Tensor:
    return transform_features(torch.tensor(_encoded(environment, observations), dtype=torch.float32, device=device))


def centralized_features(local: Tensor) -> Tensor:
    """Append the ordered joint observation from the agent's own world."""
    worlds, agents, _ = local.shape
    joint = local.reshape(worlds, 1, -1).expand(-1, agents, -1)
    return torch.cat((local, joint), dim=-1)


def _log(stream: TextIO, record: dict) -> None:
    stream.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")


def _step_episode(episode: Episode, selected: Sequence[int]) -> tuple[TurnResult, float, dict]:
    choices = dict(zip(episode.environment.agent_ids, selected, strict=True))
    actions = {
        agent: decode_action(index, episode.observations[agent])
        for agent, index in choices.items()
    }
    turn = episode.step(actions)
    record = {
        "event": "turn",
        "turn": turn.result.turn,
        "reward": turn.metrics.reward,
        "fixed_basket_fulfillment": turn.fixed_basket_fulfillment,
        "population": turn.population,
        "shrinking_basket_warnings": turn.warnings,
        "actions": {agent: ACTION_NAMES[index] for agent, index in choices.items()},
        "commands": actions,
        "outcomes": turn.result.outcomes,
        "attempted_actions": turn.result.attempted_actions,
        "rejected_actions": turn.result.rejected_actions,
    }
    return turn.result, turn.metrics.reward, record


def _episode_summary(episode: Episode) -> dict:
    summary = episode.summary()
    return {
        "turns": summary["turns"],
        "mean_reward": summary["mean_reward"],
        "mean_fixed_basket_fulfillment": summary["mean_fixed_basket_fulfillment"],
        "market_trade_units": summary["market_trade_units_by_material"],
        "population": summary["final_population"],
        "attempted_actions": summary["attempted_actions"],
        "rejected_actions": summary["rejected_actions"],
        "rejection_rate": summary["rejection_rate"],
        "rejection_reasons": summary["rejection_reasons"],
        "shrinking_basket_warnings": summary["shrinking_basket_warnings"],
    }


@dataclass(frozen=True)
class _RolloutRound:
    features: Tensor
    critic_features: Tensor | None
    actions: Tensor
    log_probs: Tensor
    values: Tensor
    rewards: Tensor
    dones: Tensor


def _stack_rounds(rounds: Sequence[_RolloutRound], bootstrap: Tensor) -> Rollout:
    critics = [row.critic_features for row in rounds if row.critic_features is not None]
    return Rollout(
        features=torch.stack([row.features for row in rounds]),
        actions=torch.stack([row.actions for row in rounds]),
        old_log_probs=torch.stack([row.log_probs for row in rounds]),
        values=torch.stack([row.values for row in rounds]),
        rewards=torch.stack([row.rewards for row in rounds]),
        dones=torch.stack([row.dones for row in rounds]),
        bootstrap_values=bootstrap,
        critic_features=torch.stack(critics) if critics else None,
    )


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

    def reset(lane: int, episode_index: int) -> Episode:
        return Episode(environments[lane], seeds[episode_index % len(seeds)])

    episode_indices = list(range(world_count))
    episodes = [reset(lane, index) for lane, index in enumerate(episode_indices)]
    feature_names = environment.feature_names
    agent_count = len(environment.agent_ids)

    def observations() -> tuple[Tensor, Tensor | None]:
        for world in environments:
            if world.feature_names != feature_names or len(world.agent_ids) != agent_count:
                raise ValueError("parallel episodes must share the same features and number of agents")
        encoded = [_encoded(episode.environment, episode.observations) for episode in episodes]
        local = transform_features(torch.tensor(encoded, dtype=torch.float32, device=device))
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
            samples = []
            for round_index in range(offset, min(rounds, offset + config.rollout_steps)):
                local, critic = observations()
                with torch.no_grad():
                    logits, value = model(local, critic)
                    distribution = Categorical(logits=logits)
                    selected = torch.multinomial(distribution.probs, 1, generator=generator).squeeze(-1)
                    log_probs = distribution.log_prob(selected)
                choices = selected.reshape(world_count, agent_count).tolist()
                results = collect(_step_episode, episodes, choices)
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
                        _log(log, {"event": "episode", "episode": episode_index + 1, **_episode_summary(episodes[lane])})
                        completed += 1
                        episode_indices[lane] += world_count
                        episodes[lane] = reset(lane, episode_indices[lane])
                samples.append(_RolloutRound(
                    features=local,
                    critic_features=critic,
                    actions=selected,
                    log_probs=log_probs,
                    values=value,
                    rewards=torch.tensor(round_rewards, device=device, dtype=value.dtype).repeat_interleave(agent_count),
                    dones=torch.tensor(round_dones, device=device, dtype=torch.bool).repeat_interleave(agent_count),
                ))
            with torch.no_grad():
                local, critic = observations()
                bootstrap = model.critic(local if critic is None else critic).squeeze(-1)
            rollout = _stack_rounds(samples, bootstrap)
            losses = update_ppo(model, optimizer, rollout, config.ppo, generator=generator)
            updates += 1
            _log(log, {"event": "update", "step": (round_index + 1) * world_count, "update": updates, **losses})

    save_checkpoint(
        checkpoint, algorithm=config.algorithm, feature_names=feature_names,
        training_config=asdict(config), critic_input_size=critic_input_size, model=model,
    )
    summary = {"steps": config.steps, "updates": updates, "completed_episodes": completed}
    _log(log, {"event": "finished", **summary})
    return summary


def load_policy(checkpoint: Path, feature_names: tuple[str, ...]) -> ActorCritic:
    saved = read_checkpoint(checkpoint, feature_names)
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
    episode = Episode(environment, scenario_seed)
    actor = load_checkpoint_actor(checkpoint, environment.feature_names, device=target)
    _log(log, {"event": "start", "mode": "evaluate", "scenario_seed": scenario_seed, "device": str(target)})
    while not environment.episode_ended:
        with torch.inference_mode():
            selected = actor(_features(environment, episode.observations, target)).argmax(dim=-1)
        _, _, record = _step_episode(episode, selected.tolist())
        _log(log, {**record, "episode": 1, "step": episode.turns})
    summary = _episode_summary(episode)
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
