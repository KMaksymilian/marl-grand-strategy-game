"""Plan experiments and verify recorded artifacts against their protocol."""

import argparse
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

from .environment import Action, Observation, SettlementEnvironment
from .experiment_artifacts import RunArtifactWriter, RuntimeMetadata, validate_artifacts
from .experiment_protocol import ExperimentProtocol, RunSpec, load_protocol
from .metrics import summarize_turn


def record_episode(
    bridge_path: str | Path,
    output_directory: str | Path,
    protocol: ExperimentProtocol,
    run: RunSpec,
    runtime: RuntimeMetadata,
    choose_actions: Callable[[Observation], Sequence[Action]],
) -> None:
    """Run a supplied policy with local observations and record each completed turn."""
    scenario = next(spec for spec in protocol.scenarios if spec.id == run.scenario_id)
    with (
        SettlementEnvironment(bridge_path, scenario.path) as environment,
        RunArtifactWriter(Path(output_directory), protocol, run, runtime) as writer,
    ):
        initial = before = environment.reset(run.seed)
        for _ in range(run.horizon):
            actions = {
                settlement_id: choose_actions(observation)
                for settlement_id, observation in before.items()
            }
            result = environment.step(actions)
            metrics = summarize_turn(initial, before, result.observations, result.outcomes)
            writer.append_turn(result.turn, metrics)
            before = result.observations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--strategy", action="append", help="Limit validation or planning to this ID")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("plan", help="Print the expected evaluation runs")
    validate = subcommands.add_parser("validate", help="Check all expected run artifacts")
    validate.add_argument("artifacts", type=Path)
    args = parser.parse_args()

    try:
        protocol = load_protocol(args.protocol)
        runs = protocol.expected_runs(args.split, strategy_ids=args.strategy)
        if args.command == "plan":
            print(json.dumps([asdict(run) for run in runs], default=str, indent=2))
            return
        issues = validate_artifacts(args.artifacts, protocol, runs=runs)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    if issues:
        parser.exit(1, "\n".join(issues) + "\n")
    print(f"Validated {len(runs)} evaluation runs.")


if __name__ == "__main__":
    main()
