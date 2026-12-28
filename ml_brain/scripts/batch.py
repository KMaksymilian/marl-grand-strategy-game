"""Serial online settlement experiments. One writer per experiment directory."""
import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copytree
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

try:
    import psutil
except ImportError:
    psutil = None

from ..algorithms.td_falcon import Config, Scale, TDFalcon
from ..algorithms.td_falcon.checkpoint import read_weights
from ..environment import DualRoleEnvironment
from ..episodes.batch_metrics import BatchMetrics
from ..episodes.model_registry import ModelRegistry
from ..episodes.sequential import Controller, CreditAssignment, Discount, Mode, _start, run_episode
from ..algorithms.td_falcon.partition import Partitioned
from ..policies.encoding.contextual import ContextEncoder
from ..policies.encoding import Encoder, Profile
from ..policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ..policies.sequential import DomainConfig
from ..policies.td_online import TDFalconLearner
from .td_falcon_online import learning_contract, fine_tune, trace_options


@dataclass(frozen=True)
class Plan:
    name: str = "settlement_pilot"
    scenario: str = "scenarios/reference-trade.toml"
    model_id: str = "settlement_agent_a"
    actor: int = 0
    seed: int = 42
    episodes: int = 50
    turns: int = 25
    turn_budget: int = 0
    checkpoint_every: int = 10
    eval_every: int = 10
    validation: int = 3
    trace: bool = False
    backend: str = "python"
    device: str | None = None
    validation_seed: int = 0
    profile: str = "compact"
    bins: int = 16
    command_limit: int = 3
    state_vigilance: float = .999
    action_vigilance: float = .999
    alpha_td: float = .5
    scale: float = 100.
    gamma_turn: float = .99
    gamma_internal: float = 1.
    lambda_environment: float = .95
    lambda_internal: float = 1.
    trace_horizon_turns: int = 10
    credit_assignment: str = "sarsa_lambda"
    epsilon_start: float = .2
    epsilon_end: float = .02
    epsilon_steps: int = 1000

    def __post_init__(self):
        for key, v in vars(self).items():
            default = getattr(Plan, key)
            if key == "device" and (v is None or isinstance(v, str) and v):
                continue
            if type(default) is int:
                if type(v) is not int or v < int(key not in ("seed", "validation_seed", "actor", "turn_budget", "eval_every")):
                    raise ValueError(key)
            elif type(default) is float:
                if type(v) not in (int, float):
                    raise ValueError(key)
            elif type(default) != type(v) or v == "":
                raise ValueError(key)
        if self.backend not in ("python", "cpu", "cuda", "auto"):
            raise ValueError("unknown backend")
        CreditAssignment(self.credit_assignment)
        Discount(self.gamma_internal, self.gamma_turn)
        if not (0 <= self.lambda_environment <= 1 and 0 <= self.lambda_internal <= 1):
            raise ValueError("lambda must be in [0,1]")
        Scale(self.scale)


def derive(seed, stream, index=0):
    # Reserve disjoint high bits for validation and future test worlds.
    prefix = {"validation": 1, "test": 2}.get(stream, 0)
    return prefix << 30 | (int(sha256(f"{seed}/{stream}/{index}".encode()).hexdigest()[:8], 16) >> 2)


def environment(p):
    return DualRoleEnvironment(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe"),
                               p.scenario, command_limit=p.command_limit)


def encoder_for(p, state):
    if p.actor not in state.settlement_observations:
        raise ValueError(f"unknown settlement {p.actor}")
    start = _start(state, ("settlement", p.actor), DomainConfig(p.bins))
    if p.profile in ("compact", "detailed"):
        return Encoder(start, Profile(p.profile))
    return ContextEncoder(start, p.profile)


def setup(p):
    with environment(p) as env:
        encoder = encoder_for(p, env.reset(derive(p.seed, "train", 1)))
    model_seed = derive(p.seed, "model")
    config = Config(encoder.state_dim, encoder.action_dim, seed=derive(model_seed, "exploration"),
                    state_vigilance=p.state_vigilance, action_vigilance=p.action_vigilance,
                    alpha_td=p.alpha_td, epsilon_start=p.epsilon_start, epsilon_end=p.epsilon_end,
                    epsilon_steps=p.epsilon_steps, backend=p.backend, device=p.device)
    contract = learning_contract(encoder, config, scale=p.scale, gamma_turn=p.gamma_turn,
                                 gamma_internal=p.gamma_internal, credit_assignment=p.credit_assignment,
                                 command_limit=p.command_limit, **trace_options(p))
    if isinstance(encoder, ContextEncoder):
        contract["projection"] = json.loads(json.dumps(encoder.schema()))
    return config, dict(contract=contract, schema=encoder.schema()["id"], model_seed=model_seed,
                        scenario_sha=sha256(Path(p.scenario).read_bytes()).hexdigest(),
                        seeds="sha256-v1", bots="reference-v1")


def episode(root, p, registry, schema, n, limit, validation=None, *, actor_timeout=30):
    start = perf_counter()
    training = validation is None
    mode = "train" if training else "eval"
    index = n if training else validation
    base = p.seed if training else (p.validation_seed or p.seed)
    seed = derive(base, "train" if training else "validation", index)
    bots = derive(base, mode + "-bots", index)
    actor = ("settlement", p.actor)
    label = f"train-{n}" if training else f"eval-{n}-{index}"
    registry.reset_episode()
    with environment(p) as env, (root / (label + ".jsonl")).open("w", encoding="utf8") as stream:
        encoder = encoder_for(p, env.reset(seed))
        if encoder.schema()["id"] != schema:
            raise ValueError("incompatible episode schema")
        model = (registry.bind_actor(p.model_id, actor, schema) if training
                 else registry.snapshot_model(p.model_id))
        log = BatchMetrics(stream, model, actor, p.trace, p.gamma_turn)
        learner = TDFalconLearner(model, encoder, Scale(p.scale), emit=log, trace=p.trace,
                                  **trace_options(p))

        def resolve(key, period):
            if key == actor and period == 0:
                return Controller(learner=learner, mode=Mode(mode))
            bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
            return Controller(agent=bot())

        report = run_episode(env, seed=seed, policy_seed=bots, resolve=resolve, episode_id=label,
                             actor_timeout_s=actor_timeout, max_turns=limit,
                             domains=DomainConfig(p.bins), reward=log.reward,
                             discount=Discount(p.gamma_internal, p.gamma_turn),
                             credit_assignment=CreditAssignment(p.credit_assignment),
                             emit=log, retain_trajectories=False)
        if report.failure:
            raise RuntimeError(report.failure)
        if report.incomplete_bootstrap:
            raise RuntimeError(f"unresolved forced turn at cutoff: {report.incomplete_bootstrap}")
        summary = log.summary()
        summary.update(context_counts=learner.created, prior_reuse=learner.prior_reuse,
                       state_dim=encoder.state_dim, action_dim=encoder.action_dim)
        if training:
            registry.release_actor(actor)
    elapsed = perf_counter() - start
    summary.update(episode=n, actor_timeout=actor_timeout, mode=mode, seed=seed, policy_seed=bots, model_id=p.model_id,
                   role=actor[0], actor=p.actor, scenario=p.scenario, turns=report.turns,
                   reason=report.reason, elapsed_s=elapsed, turns_per_s=report.turns/elapsed)
    device = getattr(model._memory, "device", "cpu")
    summary.update(backend=device.type if model._memory else "python", device=str(device), dtype="float64",
                   decisions_per_s=log.counts["voluntary"] / elapsed,
                   updates_per_s=summary["changes"]["updates"] / elapsed)
    if str(device).startswith("cuda"):
        import torch
        summary.update(vram=torch.cuda.memory_allocated(device),
                       peak_vram=torch.cuda.max_memory_allocated(device))
    if psutil is not None:
        process = psutil.Process()
        summary.update(rss=process.memory_info().rss, threads=process.num_threads(),
                       child_processes=len(process.children()))
    with (root / "episodes.jsonl").open("a", encoding="utf8") as out:
        print(json.dumps(summary, allow_nan=False), file=out)
    return report.turns


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def metrics_digest(path, length):
    result = sha256()
    with path.open("rb") as stream:
        while length:
            block = stream.read(min(length, 65536))
            if not block:
                raise ValueError("incomplete metrics")
            result.update(block)
            length -= len(block)
    return result.hexdigest()


def checkpoint(root, state, model):
    n = state["episode"]
    metrics = root / "episodes.jsonl"
    offset = metrics.stat().st_size
    with TemporaryDirectory(dir=root) as folder:
        tmp = Path(folder)
        model.save(tmp / "model.json")
        current = model.get_metrics()
        state.update(updates=current["updates"] - state.get("import_updates", 0),
                     choices=current["choices"])
        manifest = dict(state, next_episode=n+1, metrics_offset=offset,
                        metrics_hash=metrics_digest(metrics, offset), counters=current,
                        model_hash=sha256((tmp / "model.json").read_bytes()).hexdigest())
        manifest["digest"] = digest(manifest)
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2))
        destination = root / f"cp-{n}"
        if destination.exists():
            # A crash between publishing the folder and advancing latest.
            if int((root / "latest").read_text()) >= n:
                raise ValueError("refusing to overwrite committed checkpoint")
            destination.rename(root / f"orphan-{n}-{uuid4().hex}")
        tmp.rename(destination)
    pointer = root / "latest.tmp"
    pointer.write_text(str(n))
    pointer.replace(root / "latest")


def read(root, *, importing=False):
    n = int((root / "latest").read_text())
    folder = root / f"cp-{n}"
    state = json.loads((folder / "manifest.json").read_text())
    if (state.pop("digest") != digest(state) or state["version"] != 1
            or state["episode"] != n or state["next_episode"] != n+1
            or state["model_hash"] != sha256((folder / "model.json").read_bytes()).hexdigest()):
        raise ValueError("invalid experiment checkpoint")
    if metrics_digest(root / "episodes.jsonl", state["metrics_offset"]) != state["metrics_hash"]:
        raise ValueError("inconsistent metrics")
    path = folder / "model.json"
    if state["plan"]["profile"] == "partitioned":
        return state, Partitioned.load(path, importing=importing)
    return state, read_weights(path)[1] if importing else TDFalcon.load(path)


def replay(source, root, until, actor_timeout=30):
    """Fork the nearest preceding committed boundary into a new output directory."""
    if not 1 <= until <= int((source / "latest").read_text()):
        raise ValueError("episode outside committed range")
    n = max(int(d.name[3:]) for d in source.glob("cp-*")
            if d.name[3:].isdigit() and int(d.name[3:]) < until)
    folder = source / f"cp-{n}"
    state = json.loads((folder / "manifest.json").read_text())
    root.mkdir(parents=True)
    copytree(folder, root / folder.name)
    (root / "latest").write_text(str(n))
    (root / "config.json").write_text(json.dumps(state["plan"], indent=2))
    remaining = state["metrics_offset"]
    with (source / "episodes.jsonl").open("rb") as src, (root / "episodes.jsonl").open("wb") as out:
        while remaining:
            block = src.read(min(remaining, 65536))
            if not block:
                raise ValueError("missing metrics")
            out.write(block)
            remaining -= len(block)
    return run("resume", root, until=until, actor_timeout=actor_timeout)


def run(action, root, config=None, until=None, source=None, seconds=None, actor_timeout=30, backend=None, device=None):
    if actor_timeout <= 0:
        raise ValueError("positive actor timeout required")
    if seconds is not None and seconds <= 0:
        raise ValueError("seconds must be positive")
    started = perf_counter()
    if action == "replay":
        return replay(source, root, until, actor_timeout)
    fresh = action in ("train", "fine-tune")
    if fresh:
        options = json.loads(config.read_text(encoding="utf-8-sig")) if config else {}
        if "gamma_environment" in options:
            if "gamma_turn" in options:
                raise ValueError("specify only one environment discount")
            options["gamma_turn"] = options.pop("gamma_environment")
        if backend is not None:
            options.update(backend=backend, device=device)
        elif device is not None:
            options["device"] = device
        p = Plan(**options)
        cfg, identity = setup(p)
        model = Partitioned(cfg) if p.profile == "partitioned" else TDFalcon(cfg)
        state = dict(version=1, plan=asdict(p), identity=identity, episode=0, turns=0,
                     sha=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())
        if source:
            old, weights = read(source, importing=True)
            if old["identity"]["schema"] != identity["schema"] or old["plan"]["scale"] != p.scale:
                raise ValueError("incompatible import")
            model = weights.fine_tune(cfg) if isinstance(weights, Partitioned) else fine_tune(weights, cfg)
            state["import_hash"] = old["model_hash"]
            state["import_updates"] = model.get_metrics()["updates"]
        root.mkdir(parents=True)
        (root / "config.json").write_text(json.dumps(asdict(p), indent=2))
        (root / "episodes.jsonl").touch()
    else:
        state, model = read(root)
        if action == "info":
            return state
        p = Plan(**state["plan"])
        cfg, identity = setup(p)
        if "backend" not in state["plan"]:
            # Batch B predates selectable execution. Only scalar Python was available.
            state["identity"]["contract"]["config"].update(backend="python", device=None)
            state["plan"] = asdict(p)
        if (identity != state["identity"] or cfg != model.config
                or state["counters"] != model.get_metrics()):
            raise ValueError("experiment contract changed")
    registry = ModelRegistry()
    schema = identity["schema"]
    registry.register(p.model_id, "settlement", schema, model)

    def evaluate(path):
        for i in range(p.validation):
            episode(path, p, registry, schema, state["episode"], p.turns, i, actor_timeout=actor_timeout)

    if action == "eval":
        with TemporaryDirectory(dir=root) as tmp:
            evaluate(Path(tmp))
            result = root / f"validation-{state['episode']}.jsonl"
            (Path(tmp) / "episodes.jsonl").replace(result)
        return str(result)
    end = p.episodes if until is None else until
    if not state["episode"] <= end <= p.episodes:
        raise ValueError("until outside plan")
    if fresh:
        checkpoint(root, state, model)
    else:
        with (root / "episodes.jsonl").open("r+b") as out:
            out.truncate(state["metrics_offset"])
    if not state["episode"] and p.eval_every and end and not (root / "episodes.jsonl").stat().st_size:
        evaluate(root)
    for n in range(state["episode"]+1, end+1):
        limit = min(p.turns, p.turn_budget-state["turns"]) if p.turn_budget else p.turns
        if not limit:
            break
        state["turns"] += episode(root, p, registry, schema, n, limit, actor_timeout=actor_timeout)
        state["episode"] = n
        if p.eval_every and n % p.eval_every == 0:
            evaluate(root)
        expired = seconds is not None and perf_counter() - started >= seconds
        if expired or n % p.checkpoint_every == 0 or n == end or state["turns"] == p.turn_budget:
            state["status"] = "time_budget" if expired else "saved"
            checkpoint(root, state, registry.model(p.model_id))
        if expired:
            return dict(status="time_budget", episode=n, turns=state["turns"])
        print(n, state["turns"], model.get_metrics()["categories"], flush=True)
    return model.get_metrics()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    for action in ("train", "resume", "eval", "info", "fine-tune", "replay"):
        cmd = commands.add_parser(action)
        cmd.add_argument("root", type=Path)
        if action != "info":
            cmd.add_argument("--actor-timeout", type=int, default=30)
        if action in ("train", "fine-tune"):
            cmd.add_argument("--config", type=Path)
            cmd.add_argument("--backend", choices=("python", "cpu", "cuda", "auto"))
            cmd.add_argument("--device")
        if action in ("train", "fine-tune", "resume"):
            cmd.add_argument("--seconds", type=int)
        if action in ("fine-tune", "replay"):
            cmd.add_argument("--source", type=Path, required=True)
        if action not in ("eval", "info"):
            cmd.add_argument("--until", type=int, required=action == "replay")
    print(json.dumps(run(**vars(parser.parse_args()))))
