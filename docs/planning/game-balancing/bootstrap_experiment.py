"""Reproduce the paired economic bootstrap and authored-map regression runs."""

import argparse
from collections import Counter
from dataclasses import replace
from inspect import signature
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ml_brain.balancing import runner
from ml_brain.balancing.parameters import materialize_rules, rules_digest
from ml_brain.balancing.runner import Case, Experiment, write_json
from ml_brain.environment import BridgeError, DualRoleEnvironment


def holdout_starts(bridge: Path, scenario: Path) -> dict:
    accepted = []
    rejected = Counter()
    with DualRoleEnvironment(bridge, scenario) as environment:
        for seed in (701, 907, 1103, 1301, *range(1401, 2001)):
            try:
                opening = environment.reset(seed)
            except BridgeError as error:
                reason = re.search(r"NoCapitalSite\((\d+)\)$", str(error))
                if reason is None:
                    raise
                rejected[reason[1]] += 1
                continue
            if len(opening.settlement_observations) != 2 or len(opening.nation_observations) != 2:
                raise ValueError(f"unexpected seat count on seed {seed}")
            accepted.append(seed)
            if len(accepted) == 4:
                break
    if len(accepted) != 4:
        raise ValueError("could not find four legal starts in the reserved seed range")
    return {"accepted": accepted, "rejected_by_province": dict(rejected)}


def generated_cases(scenario: Path, seeds: list[int]) -> list[Case]:
    return [Case(scenario, seed, 500, ("balanced", "diplomacy"), ("balanced", "trade"), rotation)
            for seed in seeds for rotation in range(2)]


def authored_cases(scenarios: Path) -> list[Case]:
    development = [
        Case(scenarios / f"{name}.toml", seed, 160, ("balanced", "diplomacy"), ("economy", "trade"), rotation)
        for name in ("development", "shortage") for seed in (177, 251) for rotation in range(2)
    ]
    crisis = [
        Case(scenarios / f"{name}.toml", seed, 160, ("military", "defense"),
             ("balanced", "expansion"), rotation, policy_seed=31)
        for name in ("asymmetric", "recovery") for seed in (401, 509, 601) for rotation in range(2)
    ]
    return development + crisis


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cohort", required=True, choices=("diagnosis", "holdout", "authored"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--controls", action="store_true", help="run the passive and random controls")
    parser.add_argument("--legacy", action="store_true", help="use the archived 24eb54a policy factory")
    args = parser.parse_args()
    if args.legacy:
        legacy_factory = runner.make_agents
        if "capital_positions" in signature(legacy_factory).parameters:
            parser.error("--legacy requires the archived policy factory")

        def make_legacy_agents(rules, **_scenario_context):
            return legacy_factory(rules)

        runner.make_agents = make_legacy_agents
    root = Path.cwd()
    scenarios = root / "scenarios/game-balancing"
    generated = scenarios / "generated.toml"
    starts = holdout_starts(args.bridge, generated) if args.cohort == "holdout" else None
    if args.cohort == "authored":
        cases = authored_cases(scenarios)
    else:
        cases = generated_cases(generated, starts["accepted"] if starts else [401, 509])
    experiment = Experiment(args.bridge, args.output, args.workers)
    configuration = json.loads((root / "docs/planning/game-balancing/configuration.json").read_text(encoding="utf-8"))
    base_digest = rules_digest(root)
    if configuration["version"] != 1 or configuration["source_rules"] != base_digest:
        raise ValueError("the saved candidate does not match the baseline rules")
    base = experiment.run(root, base_digest, cases)
    report = {"starts": starts, "base": {"active": base}, "candidate": {}}
    with TemporaryDirectory(dir=experiment.output) as directory:
        candidate = materialize_rules(root, Path(directory) / "candidate", configuration["overrides"])
        for label, rules in (("base", root), ("candidate", candidate)):
            fingerprint = rules_digest(rules)
            if label == "candidate":
                report[label]["active"] = experiment.run(rules, fingerprint, cases, base)
            if args.controls:
                for control in ("passive", "random"):
                    controls = [replace(case, nation=(control,), settlement=(control,)) for case in cases]
                    report[label][control] = experiment.run(rules, fingerprint, controls, base)
    write_json(args.output / "report.json", report)


if __name__ == "__main__":
    main()
