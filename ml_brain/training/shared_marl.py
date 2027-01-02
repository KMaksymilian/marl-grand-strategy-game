"""Shared CUDA TD-FALCON with private on-policy trajectories per settlement."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

import psutil
import torch

from ml_brain.algorithms.td_falcon import Mode, Scale, TDFalcon
from ml_brain.encoding.rl.production import encoder_for
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.training import batch
from ml_brain.training.episode import Controller, run_episode
from ml_brain.training.rewards import SettlementReward
from ml_brain.training.td_online import TDFalconLearner

DEFAULT_SOURCE = Path("target/economic-compact/full-cp-4.json")
SCENARIOS = Path("target/economic-protocol/scenarios")


class ActorLearner(TDFalconLearner):
    """The model holds only shared estimates. Each controller owns its behavior RNG."""
    def __init__(self, model, encoder, seed, epsilon, counts, log):
        super().__init__(model, encoder, Scale(1), lambda_environment=.98, trace_horizon_turns=20)
        self.rng = Random(seed)
        self.epsilon = epsilon
        self.counts = counts
        self.log = log

    def choose(self, state, boundary):
        q = self.model.score_actions(self.encoder.state(state), self.encoder.legal(state))
        explored = self.rng.random() < self.epsilon
        pos = self.rng.randrange(len(q)) if explored else q.index(max(q))
        self.counts["bootstrap_draws" if boundary else "draws"] += 1
        self.counts["explored"] += int(explored)
        index = state.head.valid_indices[pos]
        self.log(dict(kind="bootstrap" if boundary else "decision", parameter=state.head.stage.parameter,
                      index=index, value=state.head.stage.options[pos], explored=explored))
        return index

    def select_action(self, state):
        return self.choose(state, False)

    def bootstrap_index(self, state):
        return self.choose(state, True)


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False), encoding="utf8")


def train_episode(folder, model, config, n, scenario):
    plan = batch.Plan(scenario=str(scenario))
    ids = config["ids"]
    world = batch.derive(config["seed"], "marl-world", n)
    bots = batch.derive(config["seed"], "marl-bots", n)
    counts = {i: Counter() for i in ids}
    totals = Counter()
    sha = sha256()
    started = perf_counter()
    torch.cuda.reset_peak_memory_stats()
    proc = psutil.Process()
    local_reward = SettlementReward()
    with batch.environment(plan) as env, (folder / "trace.jsonl").open("w", encoding="utf8") as trace:
        opening = env.reset(world)
        if not set(ids) <= opening.settlement_observations.keys():
            raise ValueError("learners absent from scenario")
        if len(opening.settlement_observations) != 20 or len(opening.nation_observations) != 5:
            raise ValueError("expected continental 20/5 scenario")

        def log(row):
            payload = json.dumps(row, separators=(",", ":"), sort_keys=True, allow_nan=False)
            sha.update((payload+"\n").encode())
            trace.write(payload+"\n")

        def resolve(key, period):
            role, i = key
            if role == "settlement" and i in counts:
                enc = encoder_for(replace(plan, actor=i), opening, True)
                if enc.schema()["id"] != config["encoder"]:
                    raise ValueError("production encoder schema mismatch")
                def record(row):
                    log(dict(row, episode=n, actor=i, period=period))
                learner = ActorLearner(model, enc, batch.derive(bots, f"actor-{i}-period", period),
                                       config["epsilon"], counts[i], record)
                def update(row):
                    counts[i]["updates"] += 1
                    totals["learn_ns"] += row["learn_ns"]
                    record(dict(kind="update", turn=row["turn"], decision=row["decision"],
                                category=row["category"], td=row["td_error_raw"], reward=row["reward_raw"],
                                q_next=row["q_next_selected"], closed=row["terminated"], changed=row["owner_changed"]))
                learner.emit = update
                return Controller(learner=learner, mode=Mode.TRAIN)
            bot = ReferenceNationAgent if role == "nation" else ReferenceSettlementAgent
            return Controller(agent=bot())

        def observe(event):
            if event["event"] == "turn":
                totals["rust_ns"] += event["rust_ns"]
                totals["peak_sampled_rss"] = max(totals["peak_sampled_rss"], proc.memory_info().rss)
            elif event["role"] == "settlement" and event["actor_id"] in counts:
                actor = event["actor_id"]
                for key in ("decisions", "forced", "fallbacks", "commands"):
                    counts[actor][key] += event[key]
                log(dict(kind="packet", episode=n, period=event["period"], actor=actor, turn=event["turn"],
                         actions=event["actions"], results=event["results"], reward=event["reward"]))

        report = run_episode(env, episode_id=f"marl-{n}", seed=world, policy_seed=bots,
                             domains=training_domains(plan.bins), resolve=resolve, reward=local_reward,
                             emit=observe, retain_trajectories=False, max_turns=config["turns"],
                             actor_timeout_s=60)
    if report.failure or report.reason not in ("terminated", "truncated") or report.turns != config["turns"]:
        raise RuntimeError(f"episode {n} failed: {report.reason}, {report.failure}")
    if any(item.fallbacks for item in report.metrics):
        raise RuntimeError("unexpected fallback during training")
    return dict(episode=n, scenario=str(scenario), world_seed=world, policy_seed=bots,
                turns=report.turns, closure_turns=report.closure_turns, reason=report.reason,
                elapsed_s=perf_counter()-started, rust_s=totals["rust_ns"]/1e9,
                learn_s=totals["learn_ns"]/1e9, peak_allocated=torch.cuda.max_memory_allocated(),
                peak_reserved=torch.cuda.max_memory_reserved(), rss_sample_peak_bytes=totals["peak_sampled_rss"],
                process_peak_bytes=getattr(proc.memory_info(), "peak_wset", None), per_actor=counts,
                trace_hash=sha.hexdigest(), model=model.get_metrics())


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--learners", type=int, choices=(1, 2, 5, 20), default=20)
    group.add_argument("--ids", help="comma-separated physical settlement IDs")
    cli.add_argument("--episodes", type=int, default=2)
    cli.add_argument("--turns", type=int, default=100)
    cli.add_argument("--epsilon", type=float, default=.02)
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    cli.add_argument("--selection", type=Path, default=Path("target/economic-compact/selection.json"))
    args = cli.parse_args(argv)
    if not torch.cuda.is_available():
        cli.error("shared MARL training requires CUDA PyTorch and an available GPU")
    ids = sorted(map(int, args.ids.split(","))) if args.ids else list(range(args.learners))
    if (len(ids) != len(set(ids)) or not ids or not all(0 <= i < 20 for i in ids)
            or not 1 <= args.turns <= 100 or args.episodes < 1 or not 0 <= args.epsilon <= 1):
        cli.error("invalid learners or training budget")
    selection = json.loads(args.selection.read_text())
    source_hash = file_hash(args.source)
    if selection["sha256"] != source_hash:
        raise ValueError("source model disagrees with selection manifest")
    scenarios = [SCENARIOS / f"{v}.toml" for v in ("train-0", "train-5")]
    config = dict(version=1, ids=ids, turns=args.turns, epsilon=args.epsilon, seed=args.seed,
                  source_hash=source_hash, encoder=selection["schema"], reward=SettlementReward.version,
                  lambda_environment=.98, horizon=20, gamma=.99, scale=1,
                  scenarios={str(p):file_hash(p) for p in scenarios})
    args.root.mkdir(parents=True, exist_ok=True)
    spec = args.root/"config.json"
    if spec.exists() and json.loads(spec.read_text()) != config:
        raise ValueError("incompatible run configuration")
    if not spec.exists():
        write_json(spec, config)
    last = max((int(p.name[3:]) for p in args.root.glob("cp-*") if p.name[3:].isdigit()), default=0)
    model = TDFalcon.load(args.root/f"cp-{last}"/"model.json" if last else args.source)
    if model._memory.device.type != "cuda" or model.config.max_categories != 8192:
        raise ValueError("expected bounded CUDA model")
    model.mode = Mode.TRAIN
    if not (args.root/"cp-0").exists():
        with TemporaryDirectory(dir=args.root) as tmp:
            out = Path(tmp)/"checkpoint"
            out.mkdir()
            model.save(out/"model.json")
            out.rename(args.root/"cp-0")
    for n in range(last+1, args.episodes+1):
        with TemporaryDirectory(dir=args.root) as tmp:
            out = Path(tmp)/"checkpoint"
            out.mkdir()
            metrics = train_episode(out, model, config, n, scenarios[(n-1) % len(scenarios)])
            model.save(out/"model.json")
            metrics["checkpoint_bytes"] = (out/"model.json").stat().st_size
            metrics["checkpoint_hash"] = file_hash(out/"model.json")
            write_json(out/"metrics.json", metrics)
            out.rename(args.root/f"cp-{n}")
            print(n, len(ids), metrics["turns"], metrics["elapsed_s"], flush=True)
