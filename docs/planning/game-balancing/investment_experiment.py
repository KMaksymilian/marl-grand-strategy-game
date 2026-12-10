"""Reproduce the settlement investment comparison using the release bridge."""

import argparse
from collections import Counter
from dataclasses import replace
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from ml_brain.balancing import runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest
from ml_brain.environment import BridgeError, DualRoleEnvironment

from .bootstrap_experiment import authored_cases, generated_cases


KNOWN_SEEDS = (1504, 1511, 401, 509, 1410, 1570)
RESERVED_RANGE = range(1571, 2571)


class InvestmentTrail(runner._EconomyTrail):
    def __init__(self, opening):
        super().__init__(opening)
        self.blueprints = {row["building_type"]: row for row in opening["building_types"]}
        self.production_turns = Counter()
        self.production_after_stockout_turns = Counter()
        self.stockouts = {
            material: 0 for material, units in opening["inventory"]["stored"].items() if units == 0
        }
        self.opening_stock = opening["inventory"]["stored"]
        self.final_population = opening["population"]

    def record_decision(self, actions, results, turn):
        super().record_decision(actions, results, turn)
        for result in results:
            action = actions[result["index"]]
            outcome = result["outcome"]
            if action["type"] == "construct" and outcome["status"] == "applied":
                project = self.projects[outcome["effect"]["project_id"]]
                blueprint = self.blueprints[action["building_type"]]
                project["construction_resources"] = blueprint["construction_resources"]
                project["production_building"] = bool(blueprint["recipes"])

    def record_turn(self, observation, turn):
        super().record_turn(observation, turn)
        report = observation["last_turn"]
        completed = report["completed_projects"]
        if completed:
            buildings = {(b["position"]["x"], b["position"]["y"]): b for b in observation["buildings"]}
            for project_id in completed:
                project = self.projects.get(project_id)
                if project is not None:
                    position = project["position"]
                    building = buildings[position["x"], position["y"]]
                    assert project["building_type"] == building["building_type"]
                    project["building_id"] = building["building_id"]
                    project["location_productivity"] = building["location_productivity"]
        inventory = observation["inventory"]["stored"]
        for material, units in report["produced"].items():
            if units > 0:
                self.production_turns[material] += 1
                if material in self.stockouts or not self.opening_stock.get(material, 0):
                    self.production_after_stockout_turns[material] += 1
        for material in self.opening_stock:
            if not inventory.get(material, 0):
                self.stockouts.setdefault(material, turn)
        self.final_population = observation["population"]

    def summary(self):
        return {
            **super().summary(),
            "production_turns": dict(self.production_turns),
            "production_after_stockout_turns": dict(self.production_after_stockout_turns),
            "opening_stock": self.opening_stock,
            "first_stockout": self.stockouts,
            "final_population": self.final_population,
        }


def reserve_starts(bridge, generated_scenarios, seed_range=RESERVED_RANGE):
    accepted = []
    rejected = Counter()
    with (
        DualRoleEnvironment(bridge, generated_scenarios["base"]) as base,
        DualRoleEnvironment(bridge, generated_scenarios["candidate"]) as candidate,
    ):
        for seed in seed_range:
            legal = True
            for label, environment in (("base", base), ("candidate", candidate)):
                try:
                    opening = environment.reset(seed)
                except BridgeError as error:
                    reason = re.search(r"NoCapitalSite\((\d+)\)$", str(error))
                    if reason is None:
                        raise
                    rejected[f"{label}:province_{reason[1]}"] += 1
                    legal = False
                else:
                    if (len(opening.settlement_observations) != 2 or
                            len(opening.nation_observations) != 2):
                        raise ValueError(f"unexpected seat count on seed {seed}")
            if legal:
                accepted.append(seed)
                if len(accepted) == 4:
                    return {"start": seed_range.start, "end": seed,
                            "accepted": accepted, "rejected": dict(rejected)}
    raise ValueError("could not find four legal starts in the reserved seed range")


def archived_factory(path):
    name = "ml_brain.balancing._investment_reference"
    spec = spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"expected a Python policy file at {path}")
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.make_agents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reference-policy", type=Path, help="policies.py extracted from 60c56fe")
    parser.add_argument("--reserve-only", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--reference-report", type=Path, help="reuse fixed base baskets from this report")
    args = parser.parse_args()
    if args.reference_report and args.reference_policy:
        parser.error("--reference-policy and --reference-report are mutually exclusive")
    root = Path.cwd()
    scenarios = root / "scenarios/game-balancing"
    generated = scenarios / "generated.toml"
    configuration = json.loads((root / "docs/planning/game-balancing/configuration.json").read_text(
        encoding="utf-8"
    ))
    if configuration["version"] != 1 or configuration["source_rules"] != rules_digest(root):
        raise ValueError("the saved candidate does not match the baseline rules")

    # Keep the diagnostic trace local to this CLI and include it in the resume fingerprint.
    runner._EconomyTrail = InvestmentTrail
    experiment = runner.Experiment(args.bridge, args.output, args.workers)
    fingerprint = runner.digest_file(Path(__file__))
    if args.reference_policy:
        runner.make_agents = archived_factory(args.reference_policy)
        experiment.implementation = runner.digest_json(
            (fingerprint, experiment.implementation, runner.digest_file(args.reference_policy))
        )
    else:
        experiment.implementation = runner.digest_json((fingerprint, experiment.implementation))

    reference = (json.loads(args.reference_report.read_text(encoding="utf-8"))
                 if args.reference_report else None)
    report = {}
    with TemporaryDirectory(dir=experiment.output) as directory:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        candidate_scenario = scratch / "candidate.toml"
        materialize_scenario(generated, candidate_scenario, candidate)
        starts = reserve_starts(args.bridge, {"base": generated, "candidate": candidate_scenario})
        runner.write_json(args.output / "starts.json", starts)
        if args.reserve_only:
            return
        if reference and reference["starts"] != starts:
            raise ValueError("reference legal starts changed")
        report["starts"] = starts
        cohorts = {
            "generated": generated_cases(generated, [*KNOWN_SEEDS, *starts["accepted"]]),
            "authored": authored_cases(scenarios),
        }
        for cohort, cases in cohorts.items():
            base_references = reference[cohort]["base"]["active"] if reference else None
            base = experiment.run(root, rules_digest(root), cases, base_references)
            report[cohort] = {"base": {"active": base}, "candidate": {}}
            for label, rules in (("base", root), ("candidate", candidate)):
                digest = rules_digest(rules)
                if label == "candidate":
                    report[cohort][label]["active"] = experiment.run(rules, digest, cases, base)
                if args.reference_policy and cohort == "generated":
                    for control in ("passive", "random"):
                        controls = [replace(case, nation=(control,), settlement=(control,)) for case in cases]
                        report[cohort][label][control] = experiment.run(rules, digest, controls, base)
            runner.write_json(args.output / "report.json", report)


if __name__ == "__main__":
    main()
