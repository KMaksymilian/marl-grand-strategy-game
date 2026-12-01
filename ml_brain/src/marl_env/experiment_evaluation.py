"""Evaluate reference policies and frozen checkpoints on one shared schedule."""

import json
import platform
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .environment import Action, Observation, SettlementEnvironment
from .experiment_artifacts import (
    RunArtifactWriter, RuntimeMetadata, file_sha256, validate_artifacts,
)
from .experiment_jobs import JobStatus, WorkerSettings, run_jobs, runtime_hardware
from .experiment_protocol import ExperimentProtocol, RunSpec
from .metrics import summarize_turn


ChooseBatch = Callable[[Mapping[int, Observation]], Mapping[int, Sequence[Action]]]


def record_policy_episode(
    bridge: str | Path,
    output: str | Path,
    protocol: ExperimentProtocol,
    run: RunSpec,
    runtime: RuntimeMetadata,
    make_policy: Callable[[SettlementEnvironment], ChooseBatch],
) -> None:
    scenario = next(spec for spec in protocol.scenarios if spec.id == run.scenario_id)
    with (
        SettlementEnvironment(bridge, scenario.path) as environment,
        RunArtifactWriter(Path(output), protocol, run, runtime) as writer,
    ):
        initial = before = environment.reset(run.seed)
        choose = make_policy(environment)
        for _ in range(run.horizon):
            result = environment.step(choose(before))
            metrics = summarize_turn(initial, before, result.observations, result.outcomes)
            writer.append_turn(result.turn, metrics)
            before = result.observations


def per_settlement_actions(choose: Callable[[Observation], Sequence[Action]]) -> ChooseBatch:
    return lambda batch: {settlement: choose(observation) for settlement, observation in batch.items()}


def evaluate_series(
    bridge: Path,
    output: Path,
    protocol: ExperimentProtocol,
    runs: Sequence[RunSpec],
    workers: WorkerSettings,
    *,
    revision: str,
) -> list[JobStatus]:
    import torch

    from .ippo import resolve_device
    from .model_api import load_checkpoint_policy
    from .policies import FixedRulePolicy, ShortageAwarePolicy

    baselines = {"fixed-rule": FixedRulePolicy, "shortage-aware": ShortageAwarePolicy}
    bridge = bridge.resolve(strict=True)
    torch.set_num_threads(1)
    devices = {requested: str(resolve_device(requested)) for requested in workers.devices}
    dependencies = {
        "bridge_sha256": file_sha256(bridge),
        "python": platform.python_version(),
        "torch": str(torch.__version__),
    }

    def run_episode(run: RunSpec, requested_device: str) -> JobStatus:
        device = devices[requested_device]
        runtime = RuntimeMetadata(revision, dependencies, runtime_hardware(device))

        def make_policy(environment: SettlementEnvironment) -> ChooseBatch:
            if run.checkpoint is not None:
                algorithm = run.strategy_id if run.strategy_id in ("ippo", "mappo") else None
                return load_checkpoint_policy(
                    run.checkpoint, environment, device=device, expected_algorithm=algorithm,
                ).actions_batch
            policy = baselines.get(run.strategy_id)
            if policy is None:
                raise ValueError(f"unknown reference strategy {run.strategy_id}")
            return per_settlement_actions(policy().actions)

        def verify_existing() -> JobStatus:
            issues = validate_artifacts(output, protocol, (run,), require_rules_fingerprint=True)
            if issues:
                raise ValueError("; ".join(issues))
            path = output / run.run_id / "metadata.json"
            metadata = json.loads(path.read_text(encoding="utf-8"))
            if metadata["revision"] != revision or metadata["dependencies"] != dependencies:
                raise ValueError("existing results used different code or dependencies")
            if run.checkpoint is not None and metadata["checkpoint_sha256"] != file_sha256(run.checkpoint):
                raise ValueError("existing results used a different checkpoint")
            return JobStatus(run.run_id, "skipped")

        if (output / run.run_id).exists():
            return verify_existing()
        try:
            record_policy_episode(bridge, output, protocol, run, runtime, make_policy)
        except OSError:
            if (output / run.run_id).is_dir():
                return verify_existing()
            raise
        return JobStatus(run.run_id, "completed")

    return run_jobs(runs, workers, lambda run: run.run_id, run_episode)
