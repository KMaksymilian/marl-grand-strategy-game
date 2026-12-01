"""Train independent IPPO and MAPPO runs with recoverable artifacts."""

import json
import os
import platform
import sys
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from subprocess import STDOUT, run as run_subprocess

from .experiment_artifacts import file_sha256, rules_sha256
from .experiment_jobs import JobStatus, WorkerSettings, run_jobs, runtime_hardware
from .experiment_protocol import ExperimentProtocol


_ALGORITHMS = {"ippo", "mappo"}


@dataclass(frozen=True)
class TrainingJob:
    algorithm: str
    seed: int
    checkpoint: Path

    @property
    def run_id(self) -> str:
        return f"{self.algorithm}-{self.seed}"


@contextmanager
def _checkpoint_lock(checkpoint: Path) -> Iterator[None]:
    # Keep the lock filename stable. The OS releases the lock on process exit.
    with checkpoint.with_suffix(checkpoint.suffix + ".lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError(f"checkpoint is locked by another trainer: {checkpoint}") from error
        yield


def _write_status(path: Path, status: dict) -> None:
    # A same-directory replacement publishes only complete manifests.
    with tempfile.TemporaryDirectory(prefix=".manifest-", dir=path.parent) as stage:
        temporary = Path(stage) / "status.json"
        temporary.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(path)


def _completed(job_dir: Path, checkpoint: Path, previous: dict) -> bool:
    attempt = previous.get("attempt")
    if previous.get("status") != "completed" or not isinstance(attempt, str):
        return False
    if not attempt.startswith("attempt-") or Path(attempt).name != attempt:
        return False
    try:
        return (
            file_sha256(checkpoint) == previous["checkpoint_sha256"]
            and file_sha256(job_dir / attempt / "training.jsonl") == previous["log_sha256"]
            and file_sha256(job_dir / attempt / "console.log") == previous["console_sha256"]
        )
    except (OSError, KeyError):
        return False


def _attempt_training(
    job: TrainingJob,
    job_dir: Path,
    identity: dict,
    command: list[str],
    device: str,
) -> JobStatus:
    status_path = job_dir / "status.json"
    job.checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with _checkpoint_lock(job.checkpoint):
        if status_path.exists():
            previous = json.loads(status_path.read_text(encoding="utf-8"))
            if not isinstance(previous, dict) or previous.get("identity") != identity:
                raise ValueError(f"{status_path} belongs to different training inputs")
            if _completed(job_dir, job.checkpoint, previous):
                return JobStatus(job.run_id, "skipped")
        elif job.checkpoint.exists():
            raise FileExistsError(f"refusing to overwrite an unmanaged checkpoint: {job.checkpoint}")

        attempt = Path(tempfile.mkdtemp(prefix="attempt-", dir=job_dir))
        log_path = attempt / "training.jsonl"
        console_path = attempt / "console.log"
        status = {
            "identity": identity,
            "attempt": attempt.name,
            "checkpoint": str(job.checkpoint),
            "hardware": runtime_hardware(device),
            "dependencies": {"python": platform.python_version()},
        }
        _write_status(status_path, {**status, "status": "running"})
        try:
            with tempfile.TemporaryDirectory(prefix=".checkpoint-", dir=job.checkpoint.parent) as stage:
                temporary = Path(stage) / "weights.pt"
                invocation = [
                    sys.executable, "-m", "marl_env.ippo",
                    "--checkpoint", str(temporary), "--log", str(log_path),
                    *command,
                ]
                with console_path.open("wb") as stream:
                    run_subprocess(invocation, stdout=stream, stderr=STDOUT, check=True)
                with log_path.open(encoding="utf-8") as log:
                    start = json.loads(next(log, "null"))
                if (
                    not isinstance(start, dict)
                    or start.get("event") != "start"
                    or not isinstance(start.get("device"), str)
                    or not isinstance(start.get("torch_version"), str)
                    or temporary.stat().st_size == 0
                ):
                    raise ValueError("trainer did not produce the expected checkpoint and runtime metadata")
                status["hardware"]["resolved_device"] = start["device"]
                status["dependencies"]["torch"] = start["torch_version"]
                status.update(
                    checkpoint_sha256=file_sha256(temporary),
                    log_sha256=file_sha256(log_path),
                    console_sha256=file_sha256(console_path),
                )
                temporary.replace(job.checkpoint)
            _write_status(status_path, {**status, "status": "completed"})
        except Exception as error:
            message = f"{error} (see {console_path})"
            _write_status(status_path, {**status, "status": "failed", "error": message})
            return JobStatus(job.run_id, "failed", message)
    return JobStatus(job.run_id, "completed")


def train_series(
    bridge: Path,
    output: Path,
    protocol: ExperimentProtocol,
    workers: WorkerSettings,
    *,
    revision: str,
    environments: int = 1,
    rollout_steps: int = 128,
    scenario_id: str | None = None,
    strategy_ids: Iterable[str] | None = None,
) -> list[JobStatus]:
    """Train every configured model seed, reusing verified completed jobs."""
    if environments < 1 or rollout_steps < 1 or protocol.training_budget_steps % environments:
        raise ValueError("use positive rollout steps and an environment count that divides the training budget")
    scenarios = {scenario.id: scenario.path for scenario in protocol.scenarios}
    if scenario_id is None and len(scenarios) == 1:
        scenario_id = next(iter(scenarios))
    if scenario_id not in scenarios:
        raise ValueError("choose a configured training scenario with --training-scenario")
    scenario = scenarios[scenario_id]
    strategies = {strategy.id: strategy for strategy in protocol.strategies if strategy.kind == "checkpoint"}
    selected = set(strategies if strategy_ids is None else strategy_ids)
    if not selected or not selected <= strategies.keys() or not selected <= _ALGORITHMS:
        raise ValueError("select at least one configured trainable strategy: ippo or mappo")
    jobs = [
        TrainingJob(strategy.id, seed, checkpoint)
        for strategy in protocol.strategies if strategy.id in selected
        for seed, checkpoint in strategy.checkpoints
    ]
    if len({job.checkpoint for job in jobs}) != len(jobs):
        raise ValueError("each training job requires a distinct checkpoint path")

    bridge = bridge.resolve(strict=True)
    root = output.resolve() / "training" / protocol.config_sha256
    inputs = {
        "version": 1,
        "config_sha256": protocol.config_sha256,
        "bridge_sha256": file_sha256(bridge),
        "scenario_id": scenario_id,
        "scenario_sha256": file_sha256(scenario),
        "rollout_seeds": list(protocol.seeds.train),
        "steps": protocol.training_budget_steps,
        "environments": environments,
        "rollout_steps": rollout_steps,
        "revision": revision,
    }
    fingerprint = rules_sha256(scenario, scenario.read_text(encoding="utf-8"))
    if fingerprint is not None:
        inputs["rules_sha256"] = fingerprint

    def run(job: TrainingJob, device: str) -> JobStatus:
        job_dir = root / job.run_id
        job_dir.mkdir(parents=True, exist_ok=True)
        identity = {**inputs, "algorithm": job.algorithm, "seed": job.seed}
        command = [
            "--bridge", str(bridge), "--scenario", str(scenario),
            "train", "--algorithm", job.algorithm, "--device", device,
            "--environments", str(environments), "--steps", str(protocol.training_budget_steps),
            "--rollout-steps", str(rollout_steps), "--seed", str(job.seed),
        ]
        for seed in protocol.seeds.train:
            command.extend(("--rollout-seed", str(seed)))
        return _attempt_training(job, job_dir, identity, command, device)

    return run_jobs(jobs, workers, lambda job: job.run_id, run)
