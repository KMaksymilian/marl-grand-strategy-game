"""Episode-boundary TD-FALCON training and immutable evaluation."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from time import perf_counter

from .journal import _file_sha256, _scenario_inputs
from .marl import ROOT, SCENARIO, MarlEnvironment, bridge, map_hash, seed_for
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
    scenario: str = "scenarios/continental-training.toml"
    horizon: int = 100
    nations: int = 5
    settlements: int = 20
    profile: str = PROFILE
    train_maps: tuple[int, ...] = (2114,)
    train_world_seed: int | None = 2026
    evaluation_seed: int = 99
    vigilance: tuple[float, ...] = (.96, .99, 0.)
    q_init: float = .5
    candidate_limit: int | None = None
    updates: bool = True

    def __post_init__(self):
        object.__setattr__(self, "train_maps", tuple(self.train_maps))
        object.__setattr__(self, "vigilance", tuple(self.vigilance))
        path = (ROOT / self.scenario).resolve()
        try:
            path = path.relative_to(ROOT)
        except ValueError:
            pass
        object.__setattr__(self, "scenario", path.as_posix())
        if not (0 <= self.epsilon_end <= self.epsilon_start <= 1 and self.decay > 0):
            raise ValueError("invalid exploration schedule")
        if (not self.train_maps or len(set(self.train_maps)) != len(self.train_maps)
                or any(type(s) is not int or not 0 <= s < 2**64 for s in self.train_maps)):
            raise ValueError("expected unique unsigned 64-bit training map seeds")
        if self.train_world_seed is not None and (type(self.train_world_seed) is not int
                                                  or not 0 <= self.train_world_seed < 2**64):
            raise ValueError("invalid training world seed")
        if any(type(n) is not int or n < 1 for n in (self.horizon, self.nations, self.settlements)):
            raise ValueError("invalid scenario dimensions")
        if self.nations > self.settlements:
            raise ValueError("expected at least one settlement per nation")
        if self.profile not in (PROFILE, "faction-economy-v1"):
            raise ValueError("unknown plan profile")
        if self.candidate_limit is not None and (type(self.candidate_limit) is not int or self.candidate_limit < 1):
            raise ValueError("invalid candidate budget")
        if self.profile == "faction-economy-v1" and self.candidate_limit == 1:
            raise ValueError("economic profile requires room for pass and economy")
        Falcon(vigilance=self.vigilance, q_init=self.q_init, replace_value=True)
        td_update(.5, 0., [], terminal=True, gamma=self.gamma, alpha=self.alpha)
        self.calculator()

    def calculator(self):
        return RewardCalculator(self.g_target, self.p_target, self.mode)

    def training_seeds(self, index):
        """Cycle maps, independently derive world and policy streams by episode."""
        world = (self.train_world_seed if self.train_world_seed is not None else
                 seed_for(self.seed, "training-world", index))
        return (self.train_maps[index % len(self.train_maps)], world,
                seed_for(self.seed, "train", index))


def initial(settings):
    return [Learner(seed_for(settings.seed, "explore", i), seed_for(settings.seed, "tie", i),
                    Falcon(vigilance=settings.vigilance, q_init=settings.q_init, replace_value=True))
            for i in range(settings.nations if settings.self_play else 1)]


def score(model, decision):
    s = encoding.state(decision.view)
    actions = [encoding.action(decision.view, a) for a in decision.options]
    matches = [model.search(s, a) for a in actions]
    return s, actions, [model.read(j) for j in matches], matches.count(None)


def episode(binary, map_seed, world_seed, policy_seed, settings, learners, *,
            train=False, references=(), workers=1, cutoff=None, log=None, passes=(), economic_heuristics=()):
    """Keys are current nation IDs. No actor sees the evaluator's data."""
    if len(set(learners.values())) != len(learners) or set(learners).intersection(
            set(references) | set(passes) | set(economic_heuristics)):
        raise ValueError("expected independent learners and disjoint roles")
    with bridge(binary, map_seed, scenario=settings.scenario) as engine:
        env = MarlEnvironment(engine, settings.calculator(), references=references, cutoff=cutoff,
                              profile=settings.profile, candidate_limit=settings.candidate_limit,
                              passes=passes, economic_heuristics=economic_heuristics)
        opening = env.reset(world_seed)
        digest = map_hash(env.state, horizon=settings.horizon, nations=settings.nations,
                          settlements=settings.settlements)
        if not (set(learners) | set(references) | set(passes) | set(economic_heuristics)) <= opening.keys():
            raise ValueError("unknown opening actor")
        rows = {i: [] for i in opening}
        policy = {i: RandomAgent(seed_for(policy_seed, "random", i)) for i in opening}
        ties = {i: Random(seed_for(policy_seed, "tie", i)) for i in learners}
        cache = {}

        def decide(i, decision):
            start = perf_counter()
            options = decision.options
            stats = dict(plans=len(options), collisions=0, unknown=0, q=None, delta=None, categories=0)
            stats["generation_ms"] = env.generation_ms[i]
            if i in learners:
                learner = learners[i]
                s, actions, values, unknown = score(learner.model, decision)
                eps = max(settings.epsilon_end, settings.epsilon_start -
                          (settings.epsilon_start - settings.epsilon_end) * learner.steps / settings.decay)
                j = learner.choose(values, eps if train else 0., None if train else ties[i])
                stats.update(collisions=len(actions) - len(set(actions)), unknown=unknown,
                             q=values[j], categories=len(learner.model.weights), epsilon=eps if train else 0.,
                             q_min=min(values), q_max=max(values), q_mean=sum(values) / len(values),
                             model_bytes=sum(x.nbytes for row in learner.model.weights for x in row))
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
                    value = None
                    if settings.updates:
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
                if value is not None:
                    learner.model.learn(s, a, value)
                learner.steps += 1
                rows[i][-1]["categories"] = len(learner.model.weights)
                rows[i][-1]["model_bytes"] = sum(x.nbytes for row in learner.model.weights for x in row)
            if log:
                for i, t in transitions.items():
                    print(json.dumps(dict(rows[i][-1], turn=env.state.turn, nation=i, plan=t.action.key),
                                     allow_nan=False), file=log)
        from .td_metrics import summarize
        # This is the complete *exposed* V3 projection, not the hidden Rust state or RNG.
        from .journal import _result_payload
        canonical = json.dumps(_result_payload(env.state), sort_keys=True, separators=(",", ":"), allow_nan=False)
        return dict(map_seed=map_seed, map_hash=digest, world_seed=world_seed,
                    policy_seed=policy_seed, turns=env.state.turn, transitions=sum(map(len, rows.values())),
                    learners=sorted(learners), references=sorted(references), passes=sorted(passes),
                    economic_heuristics=sorted(economic_heuristics),
                    final_observation_sha256=sha256(canonical.encode()).hexdigest(),
                    factions=[summarize(rows[i], env.state.turn_limit, settings.gamma) for i in sorted(rows)])


def _normalized_sha256(path):
    """Source/config fingerprints invariant under Git CRLF/LF checkout conversion."""
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _identity_files(settings):
    root = Path(__file__).resolve().parents[1]
    files = [root / name for name in (
        "contracts.py", "environment.py", "episodes/marl.py", "episodes/reward.py",
        "episodes/training.py", "episodes/td_metrics.py", "episodes/journal.py",
        "policies/plans.py", "policies/candidates.py",
        "policies/reference.py", "policies/numeric.py", "policies/td_encoding.py", "policies/td_falcon.py")]
    if settings.profile == "faction-economy-v1":
        files.append(root / "policies/economic.py")
    return files


def identity(binary, settings=None):
    settings = settings or Settings()
    files = _identity_files(settings)
    return dict(version=2, schema=encoding.SCHEMA, plans=settings.profile, v3_limit=5,
                code={p.relative_to(ROOT).as_posix(): _file_sha256(p) for p in files},
                binary=_file_sha256(Path(binary)), inputs=_scenario_inputs(ROOT / settings.scenario)[1])


def portable_identity(settings):
    """Validate local source and rule compatibility without requiring identical binary bytes.

    The receiving machine must build its bridge from the identified sources.
    The source digest alone cannot authenticate a separately supplied executable.
    """
    scenario = ROOT / settings.scenario
    config, raw = _scenario_inputs(scenario)
    rules = scenario.parent / config["rules_directory"]
    sources = _identity_files(settings)
    engine = [ROOT / "Cargo.toml", ROOT / "Cargo.lock", ROOT / "core/Cargo.toml",
              *sorted((ROOT / "core/src").rglob("*.rs"))]
    return dict(version=1, schema=encoding.SCHEMA, plans=settings.profile, contract=3, v3_limit=5,
                code={p.relative_to(ROOT).as_posix(): _normalized_sha256(p) for p in sources},
                engine_source={p.relative_to(ROOT).as_posix(): _normalized_sha256(p) for p in engine},
                inputs=dict(scenario_sha256=_normalized_sha256(scenario),
                            rules_sha256={name: _normalized_sha256(rules / name)
                                          for name in raw["rules_sha256"]}))


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def load(path, binary, *, evaluation=False):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    settings = Settings(**data["settings"])
    if data.get("format") == "td-falcon-evaluation-v1":
        if not evaluation:
            raise ValueError("portable evaluation export cannot resume training")
        if not Path(binary).is_file() or data["portable_identity"] != portable_identity(settings):
            raise ValueError("incompatible evaluation sources, rules, scenario or schema")
    elif data["identity"] != identity(binary, settings):
        raise ValueError("incompatible code, engine, rules, scenario or schema")
    expected = initial(settings)
    if len(data["models"]) != len(expected):
        raise ValueError("incompatible roster")
    learners = []
    for saved_model, template in zip(data["models"], expected):
        model = saved_model["model"]
        # JSON normalization compares the persisted tuples as lists and rejects
        # mismatched hyperparameters in both strict and portable checkpoints.
        if json.dumps(model["config"], sort_keys=True) != json.dumps(template.model.config, sort_keys=True):
            raise ValueError("checkpoint model configuration disagrees with settings")
        weights = model["weights"]
        steps = saved_model["steps"]
        if type(steps) is not int or steps < len(weights) or (not settings.updates and weights):
            raise ValueError("checkpoint learning history disagrees with settings")
        # continental-semantic-v1 has 198 state and 203 action features; ART
        # uses complement coding for each channel (including scalar Q).
        if any(tuple(map(len, row)) != (396, 406, 2) for row in weights):
            raise ValueError("incompatible checkpoint feature schema")
        learners.append(Learner.load(saved_model))
    history = data["history"]
    if data["schedule_position"] != len(history) or any(
            (h["map_seed"], h["world_seed"], h["policy_seed"]) != settings.training_seeds(i)
            for i, h in enumerate(history)):
        raise ValueError("checkpoint training schedule mismatch")
    return settings, learners, data["history"]


def export_evaluation(path, binary, output):
    """Write a separate evaluation-only artifact after strict checkpoint validation."""
    settings, learners, history = load(path, binary)
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    save(output, dict(format="td-falcon-evaluation-v1", source_checkpoint=_file_sha256(Path(path)),
                      portable_identity=portable_identity(settings), settings=asdict(settings),
                      history=history, schedule_position=len(history), models=[m.dump() for m in learners]))
    return dict(path=str(output), sha256=_file_sha256(output))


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
        seats = {(i + index) % settings.nations: model for i, model in enumerate(models)}
        map_seed, world_seed, policy_seed = settings.training_seeds(index)
        with (output / f"train-{index}.jsonl").open("x", encoding="utf-8") as log:
            result = episode(binary, map_seed, world_seed, policy_seed,
                             settings, seats, train=True, workers=workers, log=log)
        result.update(map_seed=map_seed, world_seed=world_seed, policy_seed=policy_seed)
        history.append({k: v for k, v in result.items() if k != "factions"})
        save(output / f"summary-{index}.json", result)
        save(output / f"checkpoint-{index+1}.json",
             dict(identity=identity(binary, settings), settings=asdict(settings), history=history,
                  schedule_position=len(history),
                  models=[m.dump() for m in models]))
    return dict(episodes=len(history), steps=[m.steps for m in models],
                categories=[len(m.model.weights) for m in models], last=result)


def execute_td(args):
    if args.workers < 1:
        raise ValueError("positive worker count required")
    if args.command == "train":
        options = asdict(load(args.resume, args.bridge)[0]) if args.resume else {}
        for name in ("seed", "mode", "self_play", "bounded", "scenario", "horizon", "nations",
                     "settlements", "profile", "candidate_limit", "train_maps", "train_world_seed",
                     "vigilance", "q_init", "epsilon_start", "epsilon_end", "decay", "updates"):
            if getattr(args, name) is not None:
                options[name] = getattr(args, name)
        if args.vary_world_seed:
            if args.train_world_seed is not None:
                raise ValueError("fixed and varied world seed are mutually exclusive")
            options["train_world_seed"] = None
        return train_run(args.bridge, args.output, Settings(**options), args.episodes,
                         resume=args.resume, workers=args.workers)
    overrides = {name: getattr(args, name) for name in
                 ("scenario", "horizon", "nations", "settlements", "profile", "candidate_limit")
                 if getattr(args, name) is not None}
    if args.checkpoint:
        settings, models, history = load(args.checkpoint, args.bridge, evaluation=True)
        if Settings(**(asdict(settings) | overrides)) != settings:
            raise ValueError("evaluate with checkpoint settings; incompatible scenario or profile override")
    else:
        settings, models, history = Settings(**overrides), [], []
    if not 0 <= args.seat < settings.nations:
        raise ValueError("seat outside configured nation roster")
    seats = {(args.seat + i) % settings.nations: model for i, model in enumerate(models)}
    baselines = sorted(set(range(settings.nations)) - seats.keys())
    refs = baselines if args.baseline == "reference" else []
    passes = baselines if args.baseline == "pass" else []
    economic_heuristics = baselines if args.baseline == "economy" else []
    map_seed = settings.train_maps[0] if args.map_seed is None else args.map_seed
    policy_seed = settings.evaluation_seed if args.seed is None else args.seed
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / "evaluation.json").exists():
        raise FileExistsError(args.output / "evaluation.json")
    with (args.output / "evaluation.jsonl").open("x", encoding="utf-8") as log:
        result = episode(args.bridge, map_seed, args.world_seed, policy_seed, settings,
                         seats, references=refs, workers=args.workers, log=log,
                         passes=passes, economic_heuristics=economic_heuristics)
    result.update(identity=identity(args.bridge, settings), settings=asdict(settings),
                  checkpoint=_file_sha256(args.checkpoint) if args.checkpoint else None,
                  known_map=any(h["map_hash"] == result["map_hash"] for h in history))
    save(args.output / "evaluation.json", result)
    return result
