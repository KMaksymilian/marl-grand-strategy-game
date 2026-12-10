"""Staged sensitivity analysis, Pareto search and independent validation."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
from random import Random
from statistics import mean

from ..environment import BridgeError, StepRejected
from .parameters import inventory, materialize_rules, rules_digest
from .runner import Case, Experiment, digest_json, write_json


_OBJECTIVES = ("fulfillment", "fulfillment_p10", "population_score", "investment_rate")


def _summary(runs: list[dict]) -> dict:
    metrics = [run["metrics"] for run in runs]
    turns = sum(run["turns"] for run in metrics)
    totals = Counter()
    effects = Counter()
    for row in metrics:
        totals.update(row["totals"])
        effects.update(row["effects"])
    return {
        "runs": len(runs),
        "fulfillment": mean(run["fulfillment"] for run in metrics),
        "fulfillment_p10": mean(run["fulfillment_p10"] for run in metrics),
        "worst_episode_fulfillment": min(run["fulfillment"] for run in metrics),
        "severe_shortage_fraction": mean(run["severe_shortage_fraction"] for run in metrics),
        "longest_severe_shortage_turns": max(run["longest_severe_shortage_turns"] for run in metrics),
        "population_score": mean(min(run["population_ratio"], 1.2) for run in metrics),
        "minimum_population_ratio": min(run["minimum_population_ratio"] for run in metrics),
        "investment_rate": sum(bool(run["totals"].get("completed_projects")) for run in metrics) / len(runs),
        "market_trades_per_turn": totals["market_trades"] / turns,
        "full_warehouse_fraction": totals["full_warehouse_samples"] / (totals["warehouse_samples"] or 1),
        "totals": dict(totals),
        "effects": dict(effects),
        "invariants": sorted({error for run in metrics for error in run["invariants"]}),
    }


def _violations(candidate: dict, baseline: dict) -> list[str]:
    totals = candidate["totals"]
    baseline_totals = baseline["totals"]
    rejection = totals.get("commands_rejected", 0) / max(totals.get("commands_submitted", 0), 1)
    baseline_rejection = baseline_totals.get("commands_rejected", 0) / max(
        baseline_totals.get("commands_submitted", 0), 1
    )
    problems = list(candidate["invariants"])
    for status in ("timeout", "backend_error", "invalid_output"):
        if totals.get(f"choice:{status}", 0):
            problems.append(f"policy_{status}")
    if candidate["minimum_population_ratio"] < max(0.5, baseline["minimum_population_ratio"] - 0.05):
        problems.append("population_collapse")
    if candidate["full_warehouse_fraction"] > max(0.5, baseline["full_warehouse_fraction"] + 0.05):
        problems.append("persistent_capacity_saturation")
    if rejection > max(0.1, baseline_rejection + 0.02):
        problems.append("command_rejection")
    return problems


def _score(result: dict) -> float:
    metrics = result["summary"]
    return (
        0.5 * metrics["fulfillment"] + 0.25 * metrics["fulfillment_p10"]
        + 0.15 * metrics["population_score"] + 0.1 * metrics["investment_rate"]
    )


def _front(results: list[dict]) -> list[dict]:
    eligible = [row for row in results if "summary" in row and not row["violations"]]
    front = []
    for row in eligible:
        scores = [row["summary"][key] for key in _OBJECTIVES]
        if any(
            all(other["summary"][key] >= value for key, value in zip(_OBJECTIVES, scores))
            and any(other["summary"][key] > value for key, value in zip(_OBJECTIVES, scores))
            for other in eligible
        ):
            continue
        front.append(row)
    return sorted(front, key=_score, reverse=True)


def _sample(parameter, rng: Random):
    low, high = parameter.bounds
    if type(parameter.value) is bool:
        return bool(rng.getrandbits(1))
    return rng.randint(low, high) if type(parameter.value) is int else round(rng.uniform(low, high), 8)


def _case_matrices(scenarios: list[Path], turns: int, holdout_turns: int, seeds: list[int], holdout: list[int]):
    cases = []
    control = []
    for scenario in scenarios[:-2]:
        for seed in seeds:
            for rotation in range(2):
                case = Case(scenario, seed, turns, ("balanced", "diplomacy"), ("economy", "trade"), rotation)
                cases.append(case)
                control.extend([
                    replace(case, nation=("passive",)),
                    replace(case, settlement=("passive",)),
                    replace(case, nation=("random",), settlement=("random",)),
                ])
    validation = []
    for scenario in scenarios[-2:]:
        for seed in holdout:
            for rotation in range(2):
                validation.append(Case(
                    scenario, seed, holdout_turns, ("military", "defense"),
                    ("balanced", "expansion"), rotation, policy_seed=31,
                ))
    return cases, control, validation


def _competence(active: list[dict], controls: list[dict]) -> dict:
    nation_passive = _summary(controls[::3])
    settlement_passive = _summary(controls[1::3])
    random_agents = _summary(controls[2::3])
    active_summary = _summary(active)
    nation_commands = sum(
        values.get("commands_applied", 0)
        for row in active
        for profile, values in row["metrics"]["by_profile"].items()
        if profile.startswith("nation:")
    )
    settlement_gain = active_summary["fulfillment"] - settlement_passive["fulfillment"]
    random_gain = active_summary["fulfillment"] - random_agents["fulfillment"]
    return {
        "qualified": (settlement_gain > 0 and random_gain >= 0 and nation_commands > 0
                      and not _violations(active_summary, active_summary)),
        "settlement_fulfillment_gain_over_passive": settlement_gain,
        "mixed_fulfillment_gain_over_random": random_gain,
        "nation_fulfillment_delta_over_passive": active_summary["fulfillment"] - nation_passive["fulfillment"],
        "nation_commands_applied": nation_commands,
        "controls": {
            "passive_nations": nation_passive,
            "passive_settlements": settlement_passive,
            "random_agents": random_agents,
        },
    }


def run_search(
    experiment: Experiment, source: Path, scenarios: list[Path], *, turns: int,
    holdout_turns: int, seeds: list[int], holdout_seeds: list[int], sensitivity: int,
    trials: int, groups: list[str], search_seed: int, selected: list[str],
) -> dict:
    if len(set(scenarios)) < 3 or len(scenarios) != len(set(scenarios)):
        raise ValueError("provide at least three distinct scenarios, with the final two reserved for holdout")
    if len({scenario.name for scenario in scenarios}) != len(scenarios):
        raise ValueError("scenario filenames must be distinct")
    if turns < 1 or holdout_turns <= turns or sensitivity < 0 or trials < 0:
        raise ValueError("use a positive search horizon, a longer holdout and nonnegative budgets")
    if (not seeds or not holdout_seeds or set(seeds) & set(holdout_seeds)
        or len(set(seeds)) != len(seeds) or len(set(holdout_seeds)) != len(holdout_seeds)
        or any(not 0 <= seed < 2**64 for seed in (*seeds, *holdout_seeds))):
        raise ValueError("seed splits must be nonempty and disjoint, with unique u64 seeds")

    cases, control, holdout = _case_matrices(scenarios, turns, holdout_turns, seeds, holdout_seeds)
    rules_hash = rules_digest(source)
    parameters = [p for p in inventory(source) if p.bounds is not None]
    if set(groups) - {p.group for p in parameters}:
        raise ValueError(f"unknown or ineligible parameter groups: {groups}")
    if set(selected) - {p.key for p in parameters}:
        raise ValueError("selected parameter keys must be eligible entries from the inventory")
    parameters = [
        p for p in parameters if (not groups or p.group in groups) and (not selected or p.key in selected)
    ]
    if not parameters:
        raise ValueError("selection contains no tunable parameters")

    def snapshot(overrides: dict) -> Path:
        destination = experiment.output / "rules" / rules_hash / digest_json(overrides)
        if not destination.exists():
            try:
                materialize_rules(source, destination, overrides)
            except FileExistsError:
                # Another invocation may have completed publishing the same snapshot.
                if not destination.is_dir():
                    raise
        return destination

    baseline_rules = snapshot({})
    if rules_digest(baseline_rules) != rules_hash:
        raise ValueError("the baseline snapshot differs from the original rules")
    base_runs = experiment.run(baseline_rules, rules_hash, cases)
    base_summary = _summary(base_runs)
    controls = experiment.run(
        baseline_rules, rules_hash, control, [row for row in base_runs for _ in range(3)]
    )
    competence = _competence(base_runs, controls)
    base = {"stage": "baseline", "overrides": {}, "summary": base_summary,
            "violations": _violations(base_summary, base_summary), "runs": base_runs}
    results = [base]
    known = {digest_json({})}
    rng = Random(search_seed)

    def evaluate(stage: str, overrides: dict) -> None:
        key = digest_json(overrides)
        if key in known:
            return
        known.add(key)
        try:
            destination = snapshot(overrides)
        except ValueError as error:
            results.append({"stage": stage, "overrides": overrides, "invalid_configuration": str(error)})
            return
        try:
            runs = experiment.run(destination, rules_digest(destination), cases, base_runs)
        except BridgeError as error:
            if not isinstance(error.__cause__, StepRejected):
                raise
            results.append({"stage": stage, "overrides": overrides, "invalid_configuration": str(error)})
            return
        summary = _summary(runs)
        results.append({"stage": stage, "overrides": overrides, "summary": summary,
                        "violations": _violations(summary, base_summary), "runs": runs})

    sampled = rng.sample(parameters, min(sensitivity, len(parameters))) if competence["qualified"] else []
    if not competence["qualified"]:
        trials = 0
    for parameter in sampled:
        for bound in parameter.bounds:
            if bound != parameter.value:
                evaluate("sensitivity", {parameter.key: bound})

    # Rank individual perturbations first, then sample related fields and combine
    # Pareto leaders across groups to expose interactions.
    ranked = sorted(
        (row for row in results[1:] if "summary" in row and not row["violations"]),
        key=lambda row: abs(_score(row) - _score(base)), reverse=True,
    )
    by_key = {parameter.key: parameter for parameter in parameters}
    priority = list(dict.fromkeys(next(iter(row["overrides"])) for row in ranked))
    grouped_budget = trials // 2
    for key in priority[:grouped_budget]:
        parameter = by_key[key]
        related = [p for p in parameters if p.group == parameter.group]
        for _ in range(max(1, grouped_budget // len(priority))):
            fields = rng.sample(related, min(3, len(related)))
            props = {p.key: _sample(p, rng) for p in fields}
            evaluate("grouped", {key: value for key, value in props.items() if value != by_key[key].value})
        if sum(row["stage"] == "grouped" for row in results) >= grouped_budget:
            break
    for _ in range(trials - sum(row["stage"] == "grouped" for row in results)):
        front = _front(results)
        combined = {}
        for parent in rng.sample(front, min(2, len(front))):
            combined.update(parent["overrides"])
        for parameter in rng.sample(parameters, min(3, len(parameters))):
            combined[parameter.key] = _sample(parameter, rng)
        evaluate("joint", {key: value for key, value in combined.items() if value != by_key[key].value})

    validation_base_runs = experiment.run(baseline_rules, rules_hash, holdout)
    validation_base = _summary(validation_base_runs)
    front = _front(results)
    contenders = [row for row in front if row["overrides"] and _score(row) > _score(base)][:1]
    validations = []
    for row in contenders:
        overrides = row["overrides"]
        destination = snapshot(overrides)
        try:
            runs = experiment.run(destination, rules_digest(destination), holdout, validation_base_runs)
        except BridgeError as error:
            if not isinstance(error.__cause__, StepRejected):
                raise
            validations.append({"overrides": overrides, "violations": ["invalid_holdout_configuration"],
                                "error": str(error)})
            continue
        summary = _summary(runs)
        violations = _violations(summary, validation_base)
        if summary["worst_episode_fulfillment"] < validation_base["worst_episode_fulfillment"] - 0.02:
            violations.append("worst_episode_regression")
        if summary["fulfillment_p10"] < validation_base["fulfillment_p10"] - 0.02:
            violations.append("shortage_tail_regression")
        check = {"overrides": overrides, "summary": summary, "runs": runs, "violations": violations}
        if _score(check) <= _score({"summary": validation_base}):
            violations.append("no_holdout_gain")
        validations.append(check)
    accepted = sorted((row for row in validations if not row["violations"]), key=_score, reverse=True)
    report = {
        "source_rules": rules_hash,
        "search_seed": search_seed,
        "eligible_parameters": len(parameters),
        "policy_qualification": competence,
        "policy_controls": controls,
        "results": results,
        "pareto_overrides": [row["overrides"] for row in front],
        "holdout_baseline": {"summary": validation_base, "runs": validation_base_runs},
        "holdout_candidates": validations,
        "selected_overrides": accepted[0]["overrides"] if accepted else {},
    }
    write_json(experiment.output / "report.json", report)
    write_json(experiment.output / "configuration.json", {
        "version": 1,
        "source_rules": rules_hash,
        "overrides": report["selected_overrides"],
        "status": "holdout_improved" if accepted else "original_reference",
    })
    return report
