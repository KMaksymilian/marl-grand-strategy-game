"""Plan, run, and verify reproducible settlement experiments."""

import argparse
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

from .environment import Action, BridgeError, Observation
from .experiment_artifacts import RuntimeMetadata, validate_artifacts
from .experiment_evaluation import evaluate_series, record_policy_episode, replay_episode
from .experiment_jobs import JobStatus, WorkerSettings, code_revision
from .experiment_protocol import ExperimentProtocol, RunSpec, load_protocol
from .experiment_training import train_series
from .policy import LocalPolicy


def record_episode(
    bridge_path: str | Path,
    output_directory: str | Path,
    protocol: ExperimentProtocol,
    run: RunSpec,
    runtime: RuntimeMetadata,
    choose_actions: Callable[[Observation], Sequence[Action]],
) -> None:
    """Run a supplied policy with local observations and record each completed turn."""
    record_policy_episode(
        bridge_path, output_directory, protocol, run, runtime,
        lambda _: LocalPolicy(choose_actions),
    )


def _worker_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--device", action="append", help="Repeat with explicit indices for multiple GPUs")
    parser.add_argument("--workers-per-device", type=int, default=1)
    parser.add_argument("--revision", help="Git revision or release identifier (defaults to source checkout)")


def _print_status(status: list[JobStatus]) -> None:
    print(json.dumps([asdict(job) for job in status], indent=2))
    if any(job.status == "failed" for job in status):
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--strategy", action="append", help="Limit the schedule to this strategy ID")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("plan", help="Print the expected evaluation runs")
    validate = subcommands.add_parser("validate", help="Check all expected run artifacts")
    validate.add_argument("artifacts", type=Path)
    train = subcommands.add_parser("train", help="Train configured models and resume incomplete jobs")
    _worker_arguments(train)
    train.add_argument("--environments", type=int, default=1)
    train.add_argument("--rollout-steps", type=int, default=128)
    train.add_argument("--training-scenario", help="Required when the protocol names several scenarios")
    evaluate = subcommands.add_parser("evaluate", help="Evaluate frozen policies on a scheduled split")
    _worker_arguments(evaluate)
    evaluate.add_argument("--trace", action="store_true", help="Record actions and outcomes for replay")
    replay = subcommands.add_parser("replay", help="Verify a recorded episode without invoking its policy")
    replay.add_argument("run_directory", type=Path)
    replay.add_argument("--bridge", required=True, type=Path)
    args = parser.parse_args()

    try:
        protocol = load_protocol(args.protocol)
        if args.command == "train":
            workers = WorkerSettings(tuple(args.device or ["auto"]), args.workers_per_device)
            _print_status(train_series(
                args.bridge, args.output, protocol, workers, revision=args.revision or code_revision(),
                environments=args.environments, rollout_steps=args.rollout_steps,
                scenario_id=args.training_scenario, strategy_ids=args.strategy,
            ))
            return
        runs = protocol.expected_runs(args.split, strategy_ids=args.strategy)
        if args.command == "plan":
            print(json.dumps([asdict(run) for run in runs], default=str, indent=2))
            return
        if args.command == "evaluate":
            workers = WorkerSettings(tuple(args.device or ["cpu"]), args.workers_per_device)
            _print_status(evaluate_series(
                args.bridge, args.output, protocol, runs, workers,
                revision=args.revision or code_revision(), trace=args.trace,
            ))
            return
        if args.command == "replay":
            run = next((item for item in runs if item.run_id == args.run_directory.name), None)
            if run is None:
                raise ValueError("run directory does not match the protocol and selected split")
            print(json.dumps(replay_episode(args.bridge, args.run_directory, protocol, run), indent=2))
            return
        issues = validate_artifacts(args.artifacts, protocol, runs=runs)
    except (BridgeError, OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    if issues:
        parser.exit(1, "\n".join(issues) + "\n")
    print(f"Validated {len(runs)} evaluation runs.")


if __name__ == "__main__":
    main()
