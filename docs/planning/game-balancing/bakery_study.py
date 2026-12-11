"""Compare construction-site reservation in paired 500-turn experiments."""

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest
from ml_brain.policies.codec import InvalidChoiceError

from . import bakery_study_metrics
from .bootstrap_experiment import authored_cases, generated_cases
from .investment_report import compact


MODES = ("baseline", "reserve", "reserve-chain")
TURNS = 500


def _episode(bridge, scenario, rules, case, mode, basket):
    reservation = bakery_study_metrics.StudyReservation(mode)
    investment = policies.SettlementHeuristic.investment
    investment_errors = []
    normalize = EpisodeOrchestrator._normalize_choice
    invalid_choices = []

    def invest(agent, observation, plan, reserve, context):
        try:
            if mode == "baseline":
                choice = investment(agent, observation, plan, reserve, context)
            else:
                with patch.object(policies, "_best_site", reservation.site_query(observation)):
                    choice = investment(agent, observation, plan, reserve, context)
            reservation.observe_investment(observation, reserve, context, choice, plan=plan)
            return choice
        except Exception as error:
            investment_errors.append(error)
            raise

    def normalize_choice(orchestrator, choice, context):
        try:
            return normalize(orchestrator, choice, context)
        except InvalidChoiceError as error:
            invalid_choices.append({
                "turn": context.turn + 1,
                "role": context.role,
                "actor": context.entity_id,
                "reason": str(error),
                "choice_excerpt": repr(choice)[:512],
            })
            raise

    with (
        patch.object(policies.SettlementHeuristic, "investment", invest),
        patch.object(EpisodeOrchestrator, "_normalize_choice", normalize_choice),
        DualRoleEnvironment(bridge, scenario) as environment,
    ):
        opening = environment.reset(case.seed)
        if opening.turn or opening.turn_limit != case.turns or opening.episode_ended:
            raise ValueError(f"{case.scenario.name} seed {case.seed}: invalid opening horizon")
        for observation in opening.settlement_observations.values():
            if any(tile["buildable"] and "commute_multiplier" not in tile
                   for tile in observation["territory"]):
                raise ValueError("the bridge did not supply exact commute for buildable territory")
        opening_digest = runner.digest_json({
            "nations": opening.nation_observations,
            "settlements": opening.settlement_observations,
        })
        capitals = runner._capital_positions(scenario, opening.settlement_observations)
        nations, settlements = policies.make_agents(rules, capital_positions=capitals)
        assignments = AssignmentPolicy(
            runner._seat_profiles(opening.nation_observations, case.nation, case.rotation),
            runner._seat_profiles(opening.settlement_observations, case.settlement, case.rotation),
            {"nation": "balanced", "settlement": "balanced"},
        )
        orchestrator = EpisodeOrchestrator(
            environment, assignments, nation_agents=nations, settlement_agents=settlements,
            policy_seed=case.policy_seed,
        )
        stats = runner._Statistics(opening, assignments, basket)
        metrics = bakery_study_metrics.StudyMetrics(reservation, stats.basket)
        state = opening
        while not state.episode_ended:
            record = orchestrator.run_turn(state)
            if investment_errors:
                raise RuntimeError(f"{case.scenario.name} seed {case.seed}, {mode}, turn {state.turn}: "
                                   "investment instrumentation failed") from investment_errors[0]
            if record.result is None or record.outcome_hook_errors or any(
                choice.status not in {"submitted", "abstain", "invalid_output"} for choice in record.intent.choices
            ):
                raise RuntimeError(f"{case.scenario.name} seed {case.seed}, {mode}, turn {state.turn}: "
                                   f"{record.failure or record.outcome_hook_errors or record.intent.choices}")
            stats.collect(record)
            metrics.collect(record)
            state = record.result.state
        if state.turn != case.turns:
            raise ValueError(f"{case.scenario.name} seed {case.seed}: ended on turn {state.turn}")
        summary = stats.summary(state)
        if summary["invariants"]:
            raise ValueError(f"{case.scenario.name} seed {case.seed}: {summary['invariants']}")
        if len(invalid_choices) != summary["totals"].get("choice:invalid_output", 0):
            raise ValueError("the invalid policy choice count does not match the recorded codec failures")
        return {
            "opening": opening_digest,
            "assignments": {
                "nation": {str(actor): profile for actor, profile in assignments.nation.items()},
                "settlement": {str(actor): profile for actor, profile in assignments.settlement.items()},
            },
            **{name: summary[name] for name in (
                "turns", "fixed_basket", "fulfillment", "fulfillment_p10",
                "longest_severe_shortage_turns", "population_ratio", "minimum_population_ratio",
                "settlement_fulfillment", "totals",
            )},
            "final_population": sum(obs["population"] for obs in state.settlement_observations.values()),
            "settlements": metrics.summary(),
            "invalid_policy_choices": invalid_choices,
        }


def _triplet(bridge, scenario, rules, case, identity, output):
    path = output / "runs" / (runner.digest_json(identity) + ".json")
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    baseline = _episode(bridge, scenario, rules, case, "baseline", None)
    episodes = {"baseline": baseline}
    for mode in MODES[1:]:
        compared = _episode(bridge, scenario, rules, case, mode, baseline["fixed_basket"])
        if any(baseline[name] != compared[name] for name in ("opening", "assignments", "turns", "fixed_basket")):
            raise ValueError("paired runs have different openings, assignments, horizons or baskets")
        episodes[mode] = compared
    result = {"identity": identity, "episodes": episodes}
    runner.write_json(path, result)
    return result


def _cohorts(path, scenarios):
    starts = json.loads(path.read_text(encoding="utf-8"))
    for name in ("diagnosis", "holdout"):
        seeds = starts[name]
        if (not seeds or any(type(seed) is not int or not 0 <= seed < 2**64 for seed in seeds)
                or len(seeds) != len(set(seeds))):
            raise ValueError(f"invalid seed manifest cohort {name}")
    if 1504 not in starts["diagnosis"] or set(starts["diagnosis"]) & set(starts["holdout"]):
        raise ValueError("the diagnostic set must include 1504 and be disjoint from the holdout")
    return {
        "diagnosis": generated_cases(scenarios / "generated.toml", starts["diagnosis"]),
        "holdout": generated_cases(scenarios / "generated.toml", starts["holdout"]),
        "authored": [replace(case, turns=TURNS) for case in authored_cases(scenarios)],
    }


def _export(path, triplets):
    rows = []
    for triplet in triplets:
        identity = triplet["identity"]
        case = identity["case"]
        for mode in MODES:
            episode = triplet["episodes"][mode]
            totals = episode["totals"]
            settlements = {
                province: {key: data[key] for key in (
                    "coverage", "fixed_coverage", "longest_shortage_by_good", "longest_basket_shortage",
                    "production", "bread_after_opening_grain", "joint_grain_bread_last_100",
                    "opening_sites", "final_population",
                )}
                for province, data in episode["settlements"].items()
            }
            rows.append({
                "cohort": identity["cohort"],
                "scenario": case["scenario"].removesuffix(".toml"),
                "rules": identity["rules_label"],
                "seed": case["seed"],
                "rotation": case["rotation"],
                "policy_seed": case["policy_seed"],
                "mode": mode,
                "turns": episode["turns"],
                "opening_sha256": episode["opening"],
                "basket_pct": f"{episode['fulfillment'] * 100:.6f}",
                "basket_p10_pct": f"{episode['fulfillment_p10'] * 100:.6f}",
                "longest_shortage": episode["longest_severe_shortage_turns"],
                "final_population": episode["final_population"],
                "population_pct": f"{episode['population_ratio'] * 100:.6f}",
                "sent_commands": totals.get("commands_submitted", 0),
                "rejected_commands": totals.get("commands_rejected", 0),
                "invalid_policy_choices": len(episode["invalid_policy_choices"]),
                "market_trades": totals.get("market_trades", 0),
                "settlements": compact(settlements),
            })
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--starts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cohort", choices=("diagnosis", "holdout", "authored"), required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    root = Path.cwd()
    cases = _cohorts(args.starts, root / "scenarios/game-balancing")[args.cohort]
    configuration = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    baseline_digest = rules_digest(root)
    if configuration["version"] != 1 or configuration["source_rules"] != baseline_digest:
        raise ValueError("the saved candidate does not match the baseline rules")
    experiment = runner.Experiment(args.bridge, args.output, args.workers)
    implementation = runner.digest_json([
        experiment.implementation,
        runner.digest_file(Path(__file__)),
        runner.digest_file(Path(bakery_study_metrics.__file__)),
    ])
    with TemporaryDirectory(dir=experiment.output) as directory:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        with ProcessPoolExecutor(max_workers=args.workers) as executor:
            futures = {}
            for label, rules, digest in (("base", root, baseline_digest),
                                         ("candidate", candidate, rules_digest(candidate))):
                scenarios = {
                    source: materialize_scenario(source, scratch / label / source.name, rules, turn_limit=TURNS)
                    for source in sorted({case.scenario for case in cases})
                }
                for case in cases:
                    identity = {
                        "cohort": args.cohort,
                        "rules_label": label,
                        "rules": digest,
                        "bridge": experiment.bridge_digest,
                        "implementation": implementation,
                        "case": case.identity,
                        "modes": MODES,
                    }
                    task = executor.submit(_triplet, experiment.bridge, scenarios[case.scenario],
                                           rules, case, identity, experiment.output)
                    futures[task] = len(futures)
            completed = {}
            for task in as_completed(futures):
                triplet = task.result()
                completed[futures[task]] = triplet
                identity = triplet["identity"]
                case = identity["case"]
                print(f"{len(completed):>3}/{len(futures)} {identity['rules_label']} "
                      f"{case['scenario']} seed {case['seed']} rotation {case['rotation']}", flush=True)
    triplets = [completed[index] for index in range(len(futures))]
    runner.write_json(experiment.output / f"{args.cohort}.json", {
        "triplet_count": len(triplets),
        "baseline_pair_count": 2 * len(triplets),
        "episode_count": len(MODES) * len(triplets),
        "triplets": triplets,
    })
    _export(experiment.output / f"{args.cohort}.csv", triplets)


if __name__ == "__main__":
    main()
