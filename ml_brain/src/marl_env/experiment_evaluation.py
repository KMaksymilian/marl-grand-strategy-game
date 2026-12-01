"""Run configured policies through the same settlement evaluation."""

import json
import platform
from collections.abc import Callable, Sequence
from pathlib import Path

from .environment import SettlementEnvironment
from .episode import Episode
from .experiment_artifacts import (
    RunArtifactWriter, RuntimeMetadata, file_sha256, validate_artifacts,
)
from .experiment_jobs import JobStatus, WorkerSettings, run_jobs, runtime_hardware
from .experiment_protocol import ExperimentProtocol, RunSpec, StrategySpec
from .model_api import HttpPolicy, load_checkpoint_policy, load_custom_policy
from .policies import FixedRulePolicy, ShortageAwarePolicy
from .policy import BatchPolicy, ChooseActions, ChooseBatch, LocalPolicy, SettlementPolicy, choose_actions


_BASELINES = {"fixed-rule": FixedRulePolicy, "shortage-aware": ShortageAwarePolicy}


def _create_policy(
    strategy: StrategySpec, run: RunSpec, environment: SettlementEnvironment, device: str,
) -> SettlementPolicy:
    if run.checkpoint is not None:
        algorithm = run.strategy_id if run.strategy_id in ("ippo", "mappo") else None
        return load_checkpoint_policy(
            run.checkpoint, environment, device=device, expected_algorithm=algorithm,
        )
    if strategy.kind == "python" and strategy.factory is not None:
        return load_custom_policy(strategy.factory, strategy.options)
    if strategy.kind == "http":
        return HttpPolicy(**strategy.options)
    if strategy.kind == "llm":
        from .llm_policy import LlmPolicy

        return LlmPolicy(**strategy.options)
    policy = _BASELINES.get(strategy.id)
    if policy is None:
        raise ValueError(f"unknown reference strategy {strategy.id}")
    return policy()


def record_policy_episode(
    bridge: str | Path,
    output: str | Path,
    protocol: ExperimentProtocol,
    run: RunSpec,
    runtime: RuntimeMetadata,
    make_policy: Callable[[SettlementEnvironment], SettlementPolicy | ChooseBatch],
    *,
    trace: bool = False,
) -> None:
    scenario = next(spec for spec in protocol.scenarios if spec.id == run.scenario_id)
    with (
        SettlementEnvironment(bridge, scenario.path) as environment,
        RunArtifactWriter(output, protocol, run, runtime, trace=trace) as writer,
    ):
        episode = Episode(environment, run.seed)
        policy = make_policy(environment)
        if not hasattr(policy, "actions") and callable(policy):
            policy = BatchPolicy(policy)
        for turn in episode.play(policy, run.horizon):
            writer.append_turn(
                turn.result.turn, turn.metrics, policy_metrics=turn.policy_metrics(),
                decision=turn.decision() if trace else None,
            )


def per_settlement_actions(choose: ChooseActions) -> ChooseBatch:
    policy = LocalPolicy(choose)
    return lambda batch: choose_actions(policy, batch)


class Evaluation:
    def __init__(
        self, bridge: Path, output: Path, protocol: ExperimentProtocol,
        revision: str, *, trace: bool,
    ):
        self.bridge = bridge.resolve(strict=True)
        self.output = output
        self.protocol = protocol
        self.revision = revision
        self.trace = trace
        self.strategies = {strategy.id: strategy for strategy in protocol.strategies}
        self.bridge_sha256 = file_sha256(self.bridge)

    def run(self, run: RunSpec, requested_device: str) -> JobStatus:
        dependencies = {"bridge_sha256": self.bridge_sha256, "python": platform.python_version()}
        device = "cpu"
        if run.checkpoint is not None:
            import torch

            from .ippo import resolve_device

            device = str(resolve_device(requested_device))
            dependencies["torch"] = str(torch.__version__)
        runtime = RuntimeMetadata(self.revision, dependencies, runtime_hardware(device))
        strategy = self.strategies[run.strategy_id]
        trace = self.trace or strategy.kind == "llm"
        directory = self.output / run.run_id
        if not directory.exists():
            try:
                record_policy_episode(
                    self.bridge, self.output, self.protocol, run, runtime,
                    lambda env: _create_policy(strategy, run, env, device), trace=trace,
                )
                return JobStatus(run.run_id, "completed")
            except OSError:
                if not directory.is_dir():
                    raise

        issues = validate_artifacts(self.output, self.protocol, (run,), require_rules_fingerprint=True)
        if issues:
            raise ValueError("; ".join(issues))
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        if metadata["revision"] != self.revision or metadata["dependencies"] != dependencies:
            raise ValueError("existing results used different code or dependencies")
        if run.checkpoint is not None and metadata["checkpoint_sha256"] != file_sha256(run.checkpoint):
            raise ValueError("existing results used a different checkpoint")
        if trace and "decisions_sha256" not in metadata:
            raise ValueError("existing results lack a decision trace; use a different output directory")
        return JobStatus(run.run_id, "skipped")


def evaluate_series(
    bridge: Path,
    output: Path,
    protocol: ExperimentProtocol,
    runs: Sequence[RunSpec],
    workers: WorkerSettings,
    *,
    revision: str,
    trace: bool = False,
) -> list[JobStatus]:
    if any(run.checkpoint is not None for run in runs):
        import torch

        torch.set_num_threads(1)
    evaluation = Evaluation(bridge, output, protocol, revision, trace=trace)
    return run_jobs(runs, workers, lambda run: run.run_id, evaluation.run)


def replay_episode(
    bridge: Path, directory: Path, protocol: ExperimentProtocol, run: RunSpec,
) -> dict:
    if directory.name != run.run_id:
        raise ValueError("trace directory must use the scheduled run ID")
    issues = validate_artifacts(directory.parent, protocol, (run,), require_rules_fingerprint=True)
    if issues:
        raise ValueError("; ".join(issues))
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    if "decisions_sha256" not in metadata:
        raise ValueError("run has no recorded decisions; evaluate it with --trace")
    scenario = next(spec for spec in protocol.scenarios if spec.id == run.scenario_id)
    with (
        SettlementEnvironment(bridge, scenario.path) as environment,
        (directory / "decisions.jsonl").open(encoding="utf-8") as source,
    ):
        episode = Episode(environment, run.seed)
        for expected, line in enumerate(source, 1):
            try:
                decision = json.loads(line)
                actions = {int(key): commands for key, commands in decision["actions"].items()}
                outcomes = decision["outcomes"]
                metrics_sha256 = decision["metrics_sha256"]
                if decision["turn"] != expected or expected > run.horizon:
                    raise ValueError("turn is out of order")
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise ValueError(f"invalid decision trace at turn {expected}: {error}") from error
            turn = episode.step(actions)
            actual_outcomes = {str(key): rows for key, rows in turn.result.outcomes.items()}
            if actual_outcomes != outcomes or turn.metrics_sha256() != metrics_sha256:
                raise ValueError(f"replay diverged at turn {expected}")
        if episode.turns != run.horizon:
            raise ValueError(f"trace recorded {episode.turns} of {run.horizon} turns")
        return episode.summary()
