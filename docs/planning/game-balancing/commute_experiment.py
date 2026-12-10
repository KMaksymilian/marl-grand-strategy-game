"""Reserve generated starts and compare exact and estimated production siting."""

import argparse
import csv
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.balancing import runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest

from .bootstrap_experiment import authored_cases, generated_cases
from .investment_experiment import KNOWN_SEEDS, archived_factory, reserve_starts
from .investment_report import compact, episode


HISTORICAL = (*KNOWN_SEEDS, 1592, 1600, 1627, 1648)
HOLDOUT_RANGE = range(1649, 2649)


def export(path, report):
    rows = []
    for cohort, rulesets in report.items():
        for rules, policies in rulesets.items():
            for reference, exact, passive, random in zip(
                *(policies[policy] for policy in ("estimate", "exact", "passive", "random")),
                strict=True,
            ):
                for policy, run in zip(("estimate", "exact", "passive", "random"),
                                       (reference, exact, passive, random), strict=True):
                    if any(reference["identity"][key] != run["identity"][key]
                           for key in ("bridge", "rules")):
                        raise ValueError("pair used different bridge or rules")
                    if reference["metrics"]["fixed_basket"] != run["metrics"]["fixed_basket"]:
                        raise ValueError("pair used different opening basket")
                    if policy == "exact" and reference["identity"]["case"] != run["identity"]["case"]:
                        raise ValueError("active pair used different case inputs")
                    row = episode(cohort, rules, policy, run)
                    trails = run["metrics"]["economy_by_settlement"]
                    completed = [project for trail in trails.values()
                                 for project in trail["construction_projects"].values()
                                 if project["production_building"] and "completed_turn" in project]
                    row["commute_matches"] = sum(project.get("commute_matches") is True for project in completed)
                    row["commute_mismatches"] = sum(project.get("commute_matches") is False for project in completed)
                    row["commute_missing"] = sum("commute_matches" not in project for project in completed)
                    row["first_produced_by_material"] = compact({
                        actor: trail["first_produced_turn"] for actor, trail in trails.items()
                    })
                    row["staffed_buildings"] = compact({
                        actor: trail["staffed_buildings"] for actor, trail in trails.items()
                    })
                    row["chain"] = compact({
                        actor: {key: value for key, value in trail["chain"].items()
                                if key not in ("samples", "bakery_site_conflicts")}
                        for actor, trail in trails.items()
                    })
                    rows.append(row)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--starts", required=True, type=Path)
    parser.add_argument("--reference-policy", type=Path, help="policies.py from bfaaf3b")
    parser.add_argument("--reserve-only", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--cohort", choices=("generated", "authored"))
    args = parser.parse_args()
    root = Path.cwd()
    scenarios = root / "scenarios/game-balancing"
    generated = scenarios / "generated.toml"
    configuration = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    baseline_digest = rules_digest(root)
    if configuration["version"] != 1 or configuration["source_rules"] != baseline_digest:
        raise ValueError("the saved candidate does not match the baseline rules")
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        if args.reserve_only:
            if args.starts.exists():
                parser.error("the reserved starts already exist")
            candidate_scenario = scratch / "candidate.toml"
            materialize_scenario(generated, candidate_scenario, candidate)
            starts = reserve_starts(args.bridge, {"base": generated, "candidate": candidate_scenario},
                                    HOLDOUT_RANGE)
            runner.write_json(args.starts, starts)
            return
        if args.reference_policy is None:
            parser.error("evaluation requires --reference-policy")
        starts = json.loads(args.starts.read_text(encoding="utf-8"))
        if (starts["start"] != HOLDOUT_RANGE.start or len(starts["accepted"]) != 4
                or sorted(set(starts["accepted"])) != starts["accepted"]
                or any(seed not in HOLDOUT_RANGE for seed in starts["accepted"])
                or starts["accepted"][-1] != starts["end"]):
            raise ValueError("invalid holdout reservation")

        from . import commute_trace

        runner._Statistics = commute_trace.CommuteStatistics
        runner._EconomyTrail = commute_trace.CommuteTrail
        exact_factory = runner.make_agents
        estimate_factory = archived_factory(args.reference_policy)
        experiment = runner.Experiment(args.bridge, args.output, args.workers)
        implementation = runner.digest_json([
            experiment.implementation, *(runner.digest_file(Path(__file__).with_name(name)) for name in (
                "commute_experiment.py", "commute_trace.py", "investment_experiment.py",
            )),
        ])
        estimate_implementation = runner.digest_json([implementation, runner.digest_file(args.reference_policy)])
        cases_by_cohort = {
            "generated": generated_cases(generated, [*HISTORICAL, *starts["accepted"]]),
            "authored": [replace(case, turns=500) for case in authored_cases(scenarios)],
        }
        report = {}
        for cohort, cases in cases_by_cohort.items():
            if args.cohort and args.cohort != cohort:
                continue
            report[cohort] = {}
            baseline = None
            for rules, directory, digest in (("base", root, baseline_digest),
                                              ("candidate", candidate, rules_digest(candidate))):
                print(f"{cohort}/{rules}: estimate ({len(cases)} episodes)", flush=True)
                runner.make_agents = estimate_factory
                experiment.implementation = estimate_implementation
                reference = experiment.run(directory, digest, cases, baseline)
                if baseline is None:
                    baseline = reference
                print(f"{cohort}/{rules}: exact", flush=True)
                runner.make_agents = exact_factory
                experiment.implementation = implementation
                exact = experiment.run(directory, digest, cases, baseline)
                policies = {"estimate": reference, "exact": exact}
                runner.make_agents = estimate_factory
                experiment.implementation = estimate_implementation
                for control in ("passive", "random"):
                    print(f"{cohort}/{rules}: {control}", flush=True)
                    controls = [replace(case, nation=(control,), settlement=(control,)) for case in cases]
                    policies[control] = experiment.run(directory, digest, controls, baseline)
                report[cohort][rules] = policies
            runner.write_json(args.output / "report.json", report)
        export(args.output / "episodes.csv", report)


if __name__ == "__main__":
    main()
