"""Episode-boundary TD-FALCON training and immutable evaluation."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from random import Random
from time import perf_counter

from .journal import _file_sha256, _scenario_inputs
from .marl import SCENARIO, MarlEnvironment, bridge, map_hash, seed_for
from .reward import RewardCalculator
from ..policies import td_encoding as encoding
from ..policies.plans import PROFILE, RandomAgent
from ..policies.td_falcon import Falcon, Learner, td_update


@dataclass(frozen=True)
class Settings:
    seed: int = 42
    self_play: bool = False
    mode: str = "balanced"
    gamma: float = .95
    alpha: float = .1
    bounded: bool = False
    epsilon_start: float = .5
    epsilon_end: float = .02
    decay: int = 500
    g_target: float = 1000.
    p_target: float = 1.2

    def __post_init__(self):
        if not (0 <= self.epsilon_end <= self.epsilon_start <= 1 and self.decay > 0):
            raise ValueError("invalid exploration schedule")
        td_update(.5, 0., [], terminal=True, gamma=self.gamma, alpha=self.alpha)
        self.calculator()

    def calculator(self):
        return RewardCalculator(self.g_target, self.p_target, self.mode)


def initial(settings):
    return [Learner(seed_for(settings.seed, "explore", i), seed_for(settings.seed, "tie", i),
                    Falcon(vigilance=(.96, .99, 0.), replace_value=True))
            for i in range(5 if settings.self_play else 1)]


def score(model, decision):
    s = encoding.state(decision.view)
    actions = [encoding.action(decision.view, a) for a in decision.options]
    matches = [model.search(s, a) for a in actions]
    return s, actions, [model.read(j) for j in matches], matches.count(None)


def episode(binary, map_seed, world_seed, policy_seed, settings, learners, *,
            train=False, references=(), workers=1, cutoff=None, log=None):
    """Keys are current nation IDs. No actor sees the evaluator's data."""
    if len(set(learners.values())) != len(learners) or set(learners).intersection(references):
        raise ValueError("expected independent learners and disjoint roles")
    with bridge(binary, map_seed) as engine:
        env = MarlEnvironment(engine, settings.calculator(), references=references, cutoff=cutoff)
        opening = env.reset(world_seed)
        digest = map_hash(env.state)
        rows = {i: [] for i in opening}
        policy = {i: RandomAgent(seed_for(policy_seed, "random", i)) for i in opening}
        ties = {i: Random(seed_for(policy_seed, "tie", i)) for i in learners}
        cache = {}

        def decide(i, decision):
            start = perf_counter()
            options = decision.options
            stats = dict(plans=len(options), collisions=0, unknown=0, q=None, delta=None, categories=0)
            if i in learners:
                learner = learners[i]
                s, actions, values, unknown = score(learner.model, decision)
                eps = max(settings.epsilon_end, settings.epsilon_start -
                          (settings.epsilon_start - settings.epsilon_end) * learner.steps / settings.decay)
                j = learner.choose(values, eps if train else 0., None if train else ties[i])
                stats.update(collisions=len(actions) - len(set(actions)), unknown=unknown,
                             q=values[j], categories=len(learner.model.weights), epsilon=eps if train else 0.)
                cache[i] = s, actions[j], stats
                chosen = options[j]
            else:
                chosen = policy[i].choose(options)
                cache[i] = None, None, stats
            stats["decision_ms"] = (perf_counter() - start) * 1000
            return chosen

        policies = {i: lambda d, i=i: decide(i, d) for i in opening}
        while env.active:
            transitions = env.step(env.choose(policies, workers))
            updates = []
            for i, t in transitions.items():
                s, a, stats = cache[i]
                if train and i in learners:
                    learner = learners[i]
                    future = [] if t.terminated else score(learner.model, t.following)[2]
                    q = stats["q"]
                    target = td_update(q, t.info["reward"], future, terminal=t.terminated,
                                       gamma=settings.gamma, alpha=1.)
                    stats["delta"] = target - q
                    value = td_update(q, t.info["reward"], future, terminal=t.terminated,
                                      gamma=settings.gamma, alpha=settings.alpha, bounded=settings.bounded)
                    updates.append((i, learner, s, a, value))
                row = dict(t.info, **stats, reason=t.reason)
                rows[i].append(row)
            # Barrier: every bootstrap used the pre-update models.
            for i, learner, s, a, value in updates:
                learner.model.learn(s, a, value)
                learner.steps += 1
                rows[i][-1]["categories"] = len(learner.model.weights)
            if log:
                for i, t in transitions.items():
                    print(json.dumps(dict(rows[i][-1], turn=env.state.turn, nation=i, plan=t.action.key),
                                     allow_nan=False), file=log)
        from .td_metrics import summarize
        return dict(map_seed=map_seed, map_hash=digest, world_seed=world_seed,
                    policy_seed=policy_seed, turns=env.state.turn, transitions=sum(map(len, rows.values())),
                    learners=sorted(learners), references=sorted(references),
                    factions=[summarize(rows[i], env.state.turn_limit, settings.gamma) for i in sorted(rows)])


def identity(binary):
    root = Path(__file__).resolve().parents[1]
    files = [root / name for name in (
        "contracts.py", "environment.py", "episodes/marl.py", "episodes/reward.py",
        "episodes/training.py", "policies/plans.py", "policies/candidates.py",
        "policies/reference.py", "policies/numeric.py", "policies/td_encoding.py", "policies/td_falcon.py")]
    return dict(version=1, schema=encoding.SCHEMA, plans=PROFILE, v3_limit=5,
                code={str(p.relative_to(root).as_posix()): _file_sha256(p) for p in files},
                binary=_file_sha256(Path(binary)), inputs=_scenario_inputs(SCENARIO)[1])


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def load(path, binary):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data["identity"] != identity(binary):
        raise ValueError("incompatible code, engine, rules, scenario or schema")
    settings = Settings(**data["settings"])
    learners = [Learner.load(d) for d in data["models"]]
    if len(learners) != (5 if settings.self_play else 1):
        raise ValueError("incompatible roster")
    return settings, learners, data["history"]


def train_run(binary, output, settings, episodes, *, resume=None, workers=1):
    output = Path(output)
    if episodes < 1:
        raise ValueError("positive episode count required")
    if resume:
        saved, models, history = load(resume, binary)
        if saved != settings:
            raise ValueError("checkpoint configuration mismatch")
    else:
        models, history = initial(settings), []
    output.mkdir(parents=True, exist_ok=True)
    for index in range(len(history), len(history) + episodes):
        for name in (f"train-{index}.jsonl", f"summary-{index}.json", f"checkpoint-{index+1}.json"):
            if (output / name).exists():
                raise FileExistsError(output / name)
    for _ in range(episodes):
        index = len(history)
        seats = {(i + index) % 5: model for i, model in enumerate(models)}
        with (output / f"train-{index}.jsonl").open("x", encoding="utf-8") as log:
            result = episode(binary, 2114, 2026, seed_for(settings.seed, "train", index),
                             settings, seats, train=True, workers=workers, log=log)
        history.append({k: v for k, v in result.items() if k != "factions"})
        save(output / f"summary-{index}.json", result)
        save(output / f"checkpoint-{index+1}.json",
             dict(identity=identity(binary), settings=asdict(settings), history=history,
                  models=[m.dump() for m in models]))
    return dict(episodes=len(history), steps=[m.steps for m in models],
                categories=[len(m.model.weights) for m in models], last=result)


def execute_td(args):
    if args.workers < 1:
        raise ValueError("positive worker count required")
    if args.command == "train":
        options = asdict(load(args.resume, args.bridge)[0]) if args.resume else {}
        for name in ("seed", "mode", "self_play", "bounded"):
            if getattr(args, name) is not None:
                options[name] = getattr(args, name)
        return train_run(args.bridge, args.output, Settings(**options), args.episodes,
                         resume=args.resume, workers=args.workers)
    settings, models, history = load(args.checkpoint, args.bridge) if args.checkpoint else (Settings(), [], [])
    seats = {(args.seat + i) % 5: model for i, model in enumerate(models)}
    refs = sorted(set(range(5)) - seats.keys()) if args.baseline == "reference" else []
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / "evaluation.json").exists():
        raise FileExistsError(args.output / "evaluation.json")
    with (args.output / "evaluation.jsonl").open("x", encoding="utf-8") as log:
        result = episode(args.bridge, args.map_seed, args.world_seed, args.seed, settings,
                         seats, references=refs, workers=args.workers, log=log)
    result.update(identity=identity(args.bridge), settings=asdict(settings),
                  checkpoint=_file_sha256(args.checkpoint) if args.checkpoint else None,
                  known_map=any(h["map_hash"] == result["map_hash"] for h in history))
    save(args.output / "evaluation.json", result)
    return result
