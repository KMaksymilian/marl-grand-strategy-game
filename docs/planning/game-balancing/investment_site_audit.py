"""Compare the reference policy's site estimates with the Rust site export."""

import argparse
from collections import Counter, defaultdict
import csv
from inspect import getmodule
import json
from math import isclose
from pathlib import Path

from ml_brain.balancing.runner import _capital_positions, write_json
from ml_brain.environment import DualRoleEnvironment
from .investment_experiment import archived_factory


def load_sites(path):
    sites = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = int(row["seed"]), int(row["actor"])
            position = int(row["x"]), int(row["y"])
            sites[key][position] = int(row["cost"]) if row["cost"] else None
    return sites


def opening_sites(bridge, scenario, sites, seeds, thresholds, policy):
    openings = {}
    full, zero = thresholds
    with DualRoleEnvironment(bridge, scenario) as environment:
        for seed in seeds:
            observations = environment.reset(seed).settlement_observations
            capitals = _capital_positions(scenario, observations)
            for actor, observation in observations.items():
                capital = capitals[actor]["x"], capitals[actor]["y"]
                land = tuple((*policy._position(tile), tile["elevation"]) for tile in observation["territory"]
                             if tile["elevation"] != "ocean")
                free = {policy._position(tile): tile for tile in observation["territory"] if tile["buildable"]}
                costs = sites[seed, actor]
                if free.keys() != costs.keys():
                    raise ValueError(f"Rust and bridge construction sites differ on seed {seed}, actor {actor}")
                deposits = {tile.get("deposit") for tile in observation["territory"] if tile["elevation"] != "ocean"}
                blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
                productive = [entry for entry in blueprints.values() if entry["recipes"]]
                useful = {
                    spot for spot, tile in free.items()
                    if any(policy._best_site([tile], entry, deposits, None) for entry in productive)
                }
                exact = {spot: (min(1.0, (zero - cost) / (zero - full)), cost)
                         for spot, cost in costs.items() if cost is not None and cost < zero}
                estimate = policy._location_estimates(capital, land, thresholds, frozenset())
                true_positive = useful & exact.keys() & estimate.keys()
                missed = useful & (exact.keys() - estimate.keys())
                false_positive = useful & (estimate.keys() - exact.keys())
                opening = {
                    "seed": seed, "actor": actor, "province": observation["province_id"],
                    "free_tiles": len(free), "blueprint_compatible_tiles": len(useful),
                    "positive_both": len(true_positive), "false_positive": len(false_positive),
                    "positive_sites_missed": [
                        {"position": spot, "cost": costs[spot]} for spot in sorted(missed)
                    ],
                    "productive_plantation_sites": sum(
                        policy._best_site([free[spot]], blueprints["plantation"], deposits, exact) is not None
                        for spot in exact
                    ),
                    "productive_bakery_sites": sum(
                        policy._best_site([free[spot]], blueprints["bakery"], deposits, exact) is not None
                        for spot in exact
                    ),
                }
                openings[seed, actor] = opening, capital, land, free, deposits, blueprints, exact
    return openings


def episode_projects(episode, openings, sites, thresholds, policy):
    case = episode["identity"]["case"]
    seed = case["seed"]
    settlements = []
    for actor, economy in episode["metrics"]["economy_by_settlement"].items():
        actor_id = int(actor)
        opening, capital, land, free, deposits, blueprints, exact = openings[seed, actor_id]
        costs = sites[seed, actor_id]
        occupied = set()
        blocked = set()
        projects = []
        wasted = Counter()
        for project in sorted(economy["construction_projects"].values(), key=lambda row: row["queued_turn"]):
            spot = policy._position(project)
            blueprint = blueprints[project["building_type"]]
            estimate = policy._location_estimates(capital, land, thresholds, frozenset(blocked))
            alternatives = {
                other for other in exact.keys() - occupied - {spot}
                if policy._best_site([free[other]], blueprint, deposits, exact)
            }
            estimated_factor, estimated_cost = estimate.get(spot, (0, None))
            zero_completion = "completed_turn" in project and spot not in exact
            astar_multiplier = exact.get(spot, (0, None))[0]
            observed = project.get("location_productivity")
            if observed is not None and not isclose(observed, astar_multiplier, abs_tol=1e-9):
                raise ValueError(f"Rust A* and completed building differ on {seed}, {actor_id}, {spot}")
            cost = blueprint["construction_resources"]
            productive = bool(blueprint["recipes"])
            projects.append({
                "building_type": project["building_type"], "position": spot,
                "queued_turn": project["queued_turn"], "completed_turn": project.get("completed_turn"),
                "estimated_cost": estimated_cost, "estimated_multiplier": estimated_factor,
                "astar_cost": costs[spot], "astar_multiplier": astar_multiplier,
                "cost": cost, "zero_productive_completion": productive and zero_completion,
                "earlier_zero_completions": len(blocked),
                "same_type_positive_sites_still_free": sorted(alternatives),
                "same_type_positive_sites_missed": sorted(alternatives - estimate.keys()),
                "ever_staffed": any(policy._position(building) == spot
                                    for building in economy["staffed_buildings"].values()),
            })
            if "completed_turn" in project:
                occupied.add(spot)
            if zero_completion:
                blocked.add(spot)
                if productive:
                    wasted.update(cost)
        settlements.append({
            "actor": actor_id, "province": opening["province"], "projects": projects,
            "wasted_construction_resources": dict(wasted),
        })
    return {
        "seed": seed, "rotation": case["rotation"], "rules": episode["identity"]["rules"],
        "fulfillment": episode["metrics"]["fulfillment"], "settlements": settlements,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--sites", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reference-policy", required=True, type=Path)
    parser.add_argument("--reference-report", required=True, type=Path)
    parser.add_argument("--seeds", nargs="+", type=int, default=[1504, 1511])
    args = parser.parse_args()
    sites = load_sites(args.sites)
    policy = getmodule(archived_factory(args.reference_policy))
    thresholds = policy.PolicyRules.load(Path.cwd()).productivity_costs
    openings = opening_sites(
        args.bridge, Path("scenarios/game-balancing/generated.toml"), sites, args.seeds, thresholds, policy,
    )
    report = json.loads(args.reference_report.read_text(encoding="utf-8"))
    episodes = [
        episode_projects(episode, openings, sites, thresholds, policy)
        for rules in report["generated"].values()
        for episode in rules["active"]
        if episode["identity"]["case"]["seed"] in args.seeds
    ]
    episodes.sort(key=lambda row: (row["seed"], row["rotation"], row["rules"]))
    write_json(args.output, {"openings": [data[0] for data in openings.values()], "episodes": episodes})


if __name__ == "__main__":
    main()
