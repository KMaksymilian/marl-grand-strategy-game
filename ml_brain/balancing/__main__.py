"""Command line entry point for repeatable balance experiments."""

import argparse
import json
from pathlib import Path

from .parameters import (
    inventory, inventory_payload, materialize_rules, materialize_scenario, rules_digest, scenario_inventory,
)
from .runner import Experiment, write_json
from .search import run_search
from .tournament import tournament


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("inventory", help="classify rules and scenario TOML leaves")
    search = commands.add_parser("search", help="measure baseline, search and independently validate")
    matches = commands.add_parser("tournament", help="run round-robin matches with rotated starting seats")
    materialize = commands.add_parser("materialize", help="recreate an isolated rules configuration")
    materialize.add_argument("--rules", type=Path, default=Path.cwd())
    materialize.add_argument("--output", type=Path, required=True)
    materialize.add_argument("--configuration", type=Path, required=True)
    materialize.add_argument("--scenario", type=Path)
    materialize.add_argument("--scenario-overrides", type=Path)
    for command in (catalog, search, matches):
        command.add_argument("--rules", type=Path, default=Path.cwd())
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--scenario", type=Path, action="append", default=[])
    for command in (search, matches):
        command.add_argument("--bridge", type=Path, required=True)
        command.add_argument("--workers", type=int, default=2)
        command.add_argument("--turns", type=int, default=24)
        command.add_argument("--seeds", type=int, nargs="+", default=[177, 251])
    matches.add_argument("--profile", action="append", required=True)
    search.add_argument("--holdout-turns", type=int, default=72)
    search.add_argument("--holdout-seeds", type=int, nargs="+", default=[401, 509])
    search.add_argument("--sensitivity", type=int, default=6)
    search.add_argument("--trials", type=int, default=6)
    search.add_argument("--search-seed", type=int, default=19)
    search.add_argument("--group", action="append", default=[])
    search.add_argument("--key", action="append", default=[])
    arguments = parser.parse_args()
    rules = arguments.rules.resolve()
    if arguments.command == "materialize":
        configuration = json.loads(arguments.configuration.read_text(encoding="utf-8"))
        if configuration.get("version") != 1 or configuration.get("source_rules") != rules_digest(rules):
            parser.error("configuration version or source rules fingerprint differs")
        if arguments.scenario_overrides and not arguments.scenario:
            parser.error("--scenario-overrides requires --scenario")
        overrides = (
            json.loads(arguments.scenario_overrides.read_text(encoding="utf-8"))
            if arguments.scenario_overrides else None
        )
        materialize_rules(rules, arguments.output, configuration["overrides"])
        if arguments.scenario:
            materialize_scenario(
                arguments.scenario, arguments.output / "scenario.toml", arguments.output, overrides,
            )
        return
    scenarios = [scenario.resolve() for scenario in arguments.scenario]
    if arguments.command == "inventory":
        write_json(arguments.output, {
            "rules": inventory_payload(inventory(rules)),
            "scenarios": {str(path): inventory_payload(scenario_inventory(path)) for path in scenarios},
        })
        return
    try:
        experiment = Experiment(arguments.bridge, arguments.output, arguments.workers)
        if arguments.command == "tournament":
            report = tournament(experiment, rules, scenarios, arguments.profile, arguments.seeds, arguments.turns)
            print(json.dumps(report["standings"], sort_keys=True))
            return
        report = run_search(
            experiment, rules, scenarios,
            turns=arguments.turns, holdout_turns=arguments.holdout_turns,
            seeds=arguments.seeds, holdout_seeds=arguments.holdout_seeds,
            sensitivity=arguments.sensitivity, trials=arguments.trials, groups=arguments.group,
            search_seed=arguments.search_seed, selected=arguments.key,
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({
        "report": str(arguments.output / "report.json"),
        "configurations": len(report["results"]),
        "holdout_candidates": len(report["holdout_candidates"]),
        "selected_overrides": report["selected_overrides"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
