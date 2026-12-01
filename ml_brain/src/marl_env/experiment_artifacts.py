"""Export and verify the completed artifacts of scheduled experiment runs."""

import csv
import hashlib
import json
import os
import tempfile
import tomllib
from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from .experiment_protocol import ExperimentProtocol, RunSpec
from .metrics import TurnMetrics


_VERSION = 1
_COLUMNS = ("turn", "settlement_id", "metric", "material", "value")
_MATERIAL_METRICS = (
    "demand", "consumed", "produced", "lost", "trade_received", "market_trade_units",
)
# Catalogs loaded by ScenarioConfig::build in the Rust bridge.
_RULE_FILES = (
    "buildings.toml", "configuration.toml", "decrees.toml", "diplomacy.toml",
    "resources.toml", "settlement_happiness.toml", "settlement_needs.toml", "units.toml",
)


@dataclass(frozen=True)
class RuntimeMetadata:
    """Provenance recorded by the runner for every evaluation."""

    revision: str
    dependencies: Mapping[str, str]
    hardware: Mapping[str, str]


def _nonempty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _runtime_errors(metadata: Mapping) -> list[str]:
    errors = []
    if not _nonempty_string(metadata.get("revision")):
        errors.append("missing code revision")
    for name in ("dependencies", "hardware"):
        values = metadata.get(name)
        if not isinstance(values, dict) or not values or not all(
            _nonempty_string(key) and _nonempty_string(value)
            for key, value in values.items()
        ):
            errors.append(f"{name} must be a nonempty map of strings")
    return errors


def file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def rules_sha256(scenario: Path, source: str) -> str | None:
    """Fingerprint the referenced rule catalogs with checkout-independent newlines."""
    data = tomllib.loads(source)
    if "rules_directory" not in data:
        return None
    directory = data["rules_directory"]
    if not isinstance(directory, str):
        raise ValueError(f"{scenario}: rules_directory must be a path")
    rules = scenario.parent / directory
    digest = hashlib.sha256()
    for name in _RULE_FILES:
        contents = (rules / name).read_text(encoding="utf-8").encode("utf-8")
        digest.update(name.encode("ascii"))
        digest.update(hashlib.sha256(contents).digest())
    return digest.hexdigest()


def _valid_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value
    )


def _identity(protocol: ExperimentProtocol, run: RunSpec, *, fingerprint_rules: bool = True) -> dict:
    scenario = next((spec for spec in protocol.scenarios if spec.id == run.scenario_id), None)
    if scenario is None:
        raise ValueError(f"unknown scenario {run.scenario_id}")
    scenario_source = scenario.path.read_text(encoding="utf-8")
    checkpoint = None
    if run.checkpoint is not None:
        try:
            checkpoint = Path(os.path.relpath(run.checkpoint, protocol.source_path.parent)).as_posix()
        except ValueError:
            checkpoint = run.checkpoint.as_posix()
    identity = {
        "version": _VERSION,
        "config_sha256": protocol.config_sha256,
        "run_id": run.run_id,
        "scenario_id": run.scenario_id,
        "scenario_sha256": hashlib.sha256(scenario_source.encode("utf-8")).hexdigest(),
        "strategy_id": run.strategy_id,
        "seed": run.seed,
        "training_seed": run.training_seed,
        "checkpoint": checkpoint,
        "horizon": run.horizon,
        "split": run.split,
    }
    if fingerprint_rules:
        fingerprint = rules_sha256(scenario.path, scenario_source)
        if fingerprint is not None:
            identity["rules_sha256"] = fingerprint
    return identity


def _turn_rows(turn: int, metrics: TurnMetrics) -> Iterable[tuple]:
    yield turn, "", "reward", "", metrics.reward
    yield turn, "", "submitted_actions", "", metrics.submitted_actions
    yield turn, "", "rejected_actions", "", metrics.rejected_actions
    if metrics.rejection_rate is not None:
        yield turn, "", "rejection_rate", "", metrics.rejection_rate
    for settlement_id, settlement in sorted(metrics.settlements.items()):
        scalars = (
            ("opening_population", settlement.opening_population),
            ("closing_population", settlement.closing_population),
            ("fulfillment", settlement.fulfillment),
            ("fixed_basket_fulfillment", settlement.fixed_basket_fulfillment),
            ("shortage", int(settlement.shortage)),
            ("market_trade_count", settlement.market_trade_count),
            ("happiness", settlement.happiness),
        )
        for name, value in scalars:
            if value is not None:
                yield turn, settlement_id, name, "", value
        for name in _MATERIAL_METRICS:
            for material, amount in sorted(getattr(settlement, name).items()):
                yield turn, settlement_id, name, material, amount


class RunArtifactWriter:
    """Stage a run and publish it only after its complete horizon is recorded."""

    def __init__(
        self,
        directory: Path | str,
        protocol: ExperimentProtocol,
        run: RunSpec,
        runtime: RuntimeMetadata,
        *,
        trace: bool = False,
    ):
        if run not in protocol.expected_runs(run.split, strategy_ids=(run.strategy_id,)):
            raise ValueError(f"{run.run_id}: run is not scheduled by the protocol")
        self._destination = Path(directory) / run.run_id
        self._horizon = run.horizon
        self._checkpoint = run.checkpoint
        self._trace = trace
        self._metadata = {
            **_identity(protocol, run),
            "revision": runtime.revision,
            "dependencies": dict(runtime.dependencies),
            "hardware": dict(runtime.hardware),
        }
        errors = _runtime_errors(self._metadata)
        if errors:
            raise ValueError("; ".join(errors))
        self._turns_written = 0
        self._stack = ExitStack()
        self._csv = None

    def __enter__(self) -> "RunArtifactWriter":
        if self._destination.exists():
            raise FileExistsError(self._destination)
        if self._checkpoint is not None:
            self._metadata["checkpoint_sha256"] = file_sha256(self._checkpoint)
        self._destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._stage = Path(self._stack.enter_context(
                tempfile.TemporaryDirectory(prefix=".staging-", dir=self._destination.parent)
            ))
            self._metrics_path = self._stage / "metrics.csv"
            self._stream = self._stack.enter_context(
                self._metrics_path.open("w", encoding="utf-8", newline="")
            )
            self._csv = csv.writer(self._stream)
            self._csv.writerow(_COLUMNS)
            if self._trace:
                self._decisions = self._stack.enter_context(
                    (self._stage / "decisions.jsonl").open("w", encoding="utf-8")
                )
            return self
        except BaseException:
            self._stack.close()
            raise

    def append_turn(
        self, turn: int, metrics: TurnMetrics, *,
        policy_metrics: Mapping[str, int | float] | None = None,
        decision: dict | None = None,
    ) -> None:
        if self._csv is None:
            raise RuntimeError("open the artifact writer before appending turns")
        if type(turn) is not int or turn != self._turns_written + 1 or turn > self._horizon:
            raise ValueError("append turns in order from 1 through the scheduled horizon")
        if self._trace:
            if decision is None or decision.get("turn") != turn:
                raise ValueError("record one decision per traced turn")
            self._decisions.write(json.dumps(decision, allow_nan=False, separators=(",", ":")) + "\n")
        self._csv.writerows(_turn_rows(turn, metrics))
        if policy_metrics:
            self._csv.writerows((turn, "", name, "", value) for name, value in policy_metrics.items())
        self._turns_written = turn

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if exc_type is None:
                if self._turns_written != self._horizon:
                    raise ValueError(
                        f"{self._destination.name}: recorded {self._turns_written} "
                        f"of {self._horizon} scheduled turns"
                    )
                self._stream.close()
                self._metadata["metrics_sha256"] = file_sha256(self._metrics_path)
                if self._trace:
                    self._decisions.close()
                    self._metadata["decisions_sha256"] = file_sha256(self._stage / "decisions.jsonl")
                (self._stage / "metadata.json").write_text(
                    json.dumps(self._metadata, indent=2, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8",
                )
                self._stage.rename(self._destination)
        finally:
            self._csv = None
            self._stack.close()


def _validate_metrics(path: Path, horizon: int) -> None:
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if tuple(next(reader, ())) != _COLUMNS:
            raise ValueError("invalid metrics CSV header")
        last_reward_turn = 0
        for row in reader:
            turn, settlement, metric, material, _ = row
            turn_number = int(turn)
            if metric == "reward" and not settlement and not material:
                if turn_number != last_reward_turn + 1:
                    raise ValueError("reward rows must cover turns in order")
                last_reward_turn = turn_number
            elif turn_number != last_reward_turn:
                raise ValueError("metrics row is outside its declared turn")
        if last_reward_turn != horizon:
            raise ValueError(f"metrics contain {last_reward_turn} turns, expected {horizon}")


def validate_artifacts(
    directory: Path | str,
    protocol: ExperimentProtocol,
    runs: Iterable[RunSpec] | None = None,
    *,
    require_rules_fingerprint: bool = False,
) -> list[str]:
    """Return all missing or invalid artifact problems for the selected schedule."""
    directory = Path(directory)
    if runs is None:
        runs = protocol.expected_runs()
    issues = []
    for run in runs:
        run_directory = directory / run.run_id
        if not run_directory.is_dir():
            issues.append(f"{run.run_id}: missing run")
            continue
        try:
            metadata = json.loads((run_directory / "metadata.json").read_text(encoding="utf-8"))
            if not isinstance(metadata, dict):
                raise ValueError("metadata must be a JSON object")
        except (OSError, ValueError) as error:
            issues.append(f"{run.run_id}: cannot read metadata: {error}")
            continue
        errors = _runtime_errors(metadata)
        try:
            identity = _identity(
                protocol, run,
                fingerprint_rules=require_rules_fingerprint or "rules_sha256" in metadata,
            )
        except (OSError, ValueError) as error:
            issues.append(f"{run.run_id}: cannot resolve run configuration: {error}")
            continue
        for field, expected in identity.items():
            actual = metadata.get(field)
            if field not in metadata or type(actual) is not type(expected) or actual != expected:
                errors.append(f"missing or mismatched {field}")
        if "rules_sha256" in metadata and "rules_sha256" not in identity:
            errors.append("unexpected rules_sha256")
        if run.checkpoint is not None and not _valid_sha256(metadata.get("checkpoint_sha256")):
            errors.append("missing or invalid checkpoint_sha256")
        try:
            metrics_path = run_directory / "metrics.csv"
            if file_sha256(metrics_path) != metadata.get("metrics_sha256"):
                errors.append("missing or mismatched metrics_sha256")
            _validate_metrics(metrics_path, run.horizon)
        except (OSError, ValueError, csv.Error) as error:
            errors.append(f"invalid metrics CSV: {error}")
        if "decisions_sha256" in metadata:
            try:
                if file_sha256(run_directory / "decisions.jsonl") != metadata["decisions_sha256"]:
                    errors.append("mismatched decisions_sha256")
            except OSError as error:
                errors.append(f"cannot read decisions trace: {error}")
        issues.extend(f"{run.run_id}: {error}" for error in errors)
    return issues
