"""Versioned configuration and run identities for settlement experiments."""

import hashlib
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path


class ProtocolError(ValueError):
    """The experiment configuration is invalid."""


@dataclass(frozen=True)
class SeedSets:
    train: tuple[int, ...]
    validation: tuple[int, ...]
    test: tuple[int, ...]


@dataclass(frozen=True)
class ScenarioSpec:
    id: str
    path: Path


@dataclass(frozen=True)
class StrategySpec:
    id: str
    kind: str
    checkpoints: tuple[tuple[int, Path], ...] = ()
    factory: str | None = None
    options: dict = field(default_factory=dict)


@dataclass(frozen=True)
class RunSpec:
    run_id: str
    scenario_id: str
    strategy_id: str
    seed: int
    training_seed: int | None
    checkpoint: Path | None
    horizon: int
    split: str


@dataclass(frozen=True)
class ExperimentProtocol:
    version: int
    source_path: Path
    config_sha256: str
    horizon: int
    training_budget_steps: int
    seeds: SeedSets
    training_seeds: tuple[int, ...]
    scenarios: tuple[ScenarioSpec, ...]
    strategies: tuple[StrategySpec, ...]

    def expected_runs(
        self, split: str = "test", *, strategy_ids: Iterable[str] | None = None
    ) -> tuple[RunSpec, ...]:
        """Expand one evaluation split into comparable scenario-policy runs."""
        if split not in ("validation", "test"):
            raise ProtocolError("evaluation split must be validation or test")
        known_ids = {strategy.id for strategy in self.strategies}
        selected = known_ids if strategy_ids is None else set(strategy_ids)
        if not selected or not selected <= known_ids:
            raise ProtocolError("strategy selection must contain known strategy IDs")

        runs = []
        for scenario in self.scenarios:
            for strategy in self.strategies:
                if strategy.id not in selected:
                    continue
                checkpoints = strategy.checkpoints or ((None, None),)
                for training_seed, checkpoint in checkpoints:
                    for seed in getattr(self.seeds, split):
                        identity = (
                            f"{self.config_sha256}:{scenario.id}:{strategy.id}"
                            f":{split}:{seed}:{training_seed}"
                        )
                        run_id = "run-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
                        runs.append(
                            RunSpec(
                                run_id, scenario.id, strategy.id, seed, training_seed,
                                checkpoint, self.horizon, split,
                            )
                        )
        return tuple(runs)


def _validate_keys(data: dict, expected: set[str], context: str) -> None:
    if not isinstance(data, dict):
        raise ProtocolError(f"{context} must be a table")
    missing = expected - data.keys()
    extra = data.keys() - expected
    if missing or extra:
        raise ProtocolError(f"{context}: missing fields {sorted(missing)}, unknown fields {sorted(extra)}")


def _positive_int(value: object, context: str) -> int:
    if type(value) is not int or value < 1:
        raise ProtocolError(f"{context} must be a positive integer")
    return value


def _seed_list(value: object, context: str) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise ProtocolError(f"{context} must be a nonempty seed array")
    if any(type(seed) is not int or not 0 <= seed < 2**64 for seed in value):
        raise ProtocolError(f"{context} must contain unsigned 64-bit integers")
    if len(set(value)) != len(value):
        raise ProtocolError(f"{context} must not contain duplicate seeds")
    return tuple(value)


def _entries(value: object, context: str) -> list[dict]:
    if not isinstance(value, list) or not value or not all(isinstance(item, dict) for item in value):
        raise ProtocolError(f"{context} must be a nonempty array of tables")
    ids = set()
    for item in value:
        entry_id = item.get("id")
        if not isinstance(entry_id, str) or re.fullmatch(r"[a-z0-9][a-z0-9_-]*", entry_id) is None:
            raise ProtocolError(f"{context} requires nonempty lowercase IDs using a-z, 0-9, _ or -")
        if entry_id in ids:
            raise ProtocolError(f"duplicate {context} ID {entry_id}")
        ids.add(entry_id)
    return value


def _resolve_path(root: Path, value: object, context: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError(f"{context} must be a nonempty path")
    return (root / value).resolve()


def _scenarios(value: object, root: Path, horizon: int) -> tuple[ScenarioSpec, ...]:
    scenarios = []
    for item in _entries(value, "scenarios"):
        _validate_keys(item, {"id", "path"}, "scenario")
        scenario_id = item["id"]
        path = _resolve_path(root, item["path"], f"scenario {scenario_id}")
        try:
            scenario = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ProtocolError(f"scenario {scenario_id} cannot be loaded from {path}: {error}") from error
        limit = _positive_int(scenario.get("turn_limit"), f"scenario {scenario_id} turn_limit")
        if horizon > limit:
            raise ProtocolError(f"horizon {horizon} exceeds scenario {scenario_id} turn_limit {limit}")
        scenarios.append(ScenarioSpec(scenario_id, path))
    return tuple(scenarios)


def _strategies(
    value: object, root: Path, training_seeds: tuple[int, ...]
) -> tuple[StrategySpec, ...]:
    strategies = []
    for item in _entries(value, "strategies"):
        strategy_id = item["id"]
        kind = item.get("kind")
        keys = {"id", "kind"}
        checkpoints = ()
        factory = None
        options = {}
        if kind == "checkpoint":
            keys.add("checkpoints")
            checkpoint_paths = item.get("checkpoints")
            expected = {str(seed) for seed in training_seeds}
            _validate_keys(checkpoint_paths, expected, f"strategy {strategy_id} checkpoints")
            checkpoints = tuple(
                (seed, _resolve_path(root, checkpoint_paths[str(seed)], f"checkpoint for {strategy_id}/{seed}"))
                for seed in training_seeds
            )
            if len({path for _, path in checkpoints}) != len(checkpoints):
                raise ProtocolError(f"strategy {strategy_id} requires a distinct checkpoint per training seed")
        elif kind in ("python", "http", "llm"):
            if kind == "python":
                keys.add("factory")
                factory = item.get("factory")
                if not isinstance(factory, str) or not re.fullmatch(r"[^:\s]+:[^:\s]+", factory):
                    raise ProtocolError(f"strategy {strategy_id} requires factory = 'module:name'")
            if "options" in item:
                keys.add("options")
                options = item["options"]
                if not isinstance(options, dict):
                    raise ProtocolError(f"strategy {strategy_id} options must be a table")
            required = {"http": ("url",), "llm": ("endpoint", "model")}.get(kind, ())
            for name in required:
                if not isinstance(options.get(name), str) or not options[name].strip():
                    raise ProtocolError(f"strategy {strategy_id} requires options.{name}")
        elif kind != "baseline":
            raise ProtocolError(f"strategy {strategy_id} kind must be baseline, checkpoint, python, http, or llm")
        _validate_keys(item, keys, f"strategy {strategy_id}")
        strategies.append(StrategySpec(strategy_id, kind, checkpoints, factory, options))
    return tuple(strategies)


def load_protocol(path: Path | str) -> ExperimentProtocol:
    """Load a version-one TOML protocol and validate its evaluation inputs."""
    source_path = Path(path).resolve()
    try:
        source = source_path.read_text(encoding="utf-8")
        data = tomllib.loads(source)
    except (OSError, ValueError) as error:
        raise ProtocolError(f"cannot load protocol from {source_path}: {error}") from error

    _validate_keys(
        data,
        {"version", "horizon", "seeds", "training", "scenarios", "strategies"},
        "experiment protocol",
    )
    if type(data["version"]) is not int or data["version"] != 1:
        raise ProtocolError("experiment protocol version must be 1")
    horizon = _positive_int(data["horizon"], "horizon")
    seed_data = data["seeds"]
    _validate_keys(seed_data, {"train", "validation", "test"}, "seeds")
    seeds = SeedSets(
        train=_seed_list(seed_data["train"], "seeds.train"),
        validation=_seed_list(seed_data["validation"], "seeds.validation"),
        test=_seed_list(seed_data["test"], "seeds.test"),
    )
    train, validation, test = set(seeds.train), set(seeds.validation), set(seeds.test)
    if train & validation or train & test or validation & test:
        raise ProtocolError("train, validation, and test scenario seeds must not overlap")

    training = data["training"]
    _validate_keys(training, {"budget_steps", "seeds"}, "training")
    training_budget_steps = _positive_int(training["budget_steps"], "training.budget_steps")
    training_seeds = _seed_list(training["seeds"], "training.seeds")
    return ExperimentProtocol(
        version=1,
        source_path=source_path,
        config_sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
        horizon=horizon,
        training_budget_steps=training_budget_steps,
        seeds=seeds,
        training_seeds=training_seeds,
        scenarios=_scenarios(data["scenarios"], source_path.parent, horizon),
        strategies=_strategies(data["strategies"], source_path.parent, training_seeds),
    )
