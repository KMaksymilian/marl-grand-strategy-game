"""Trace local grain and bread production with scripted or active settlement decisions."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from ml_brain import AssignmentPolicy, EpisodeOrchestrator
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario
from ml_brain.balancing.policies import make_agents
from ml_brain.balancing.runner import _capital_positions, _seat_profiles
from ml_brain.contracts import SettlementDecision, TurnRequest
from ml_brain.environment import DualRoleEnvironment

from .bootstrap_experiment import generated_cases


CHAIN_BUILDINGS = ("plantation", "bakery")


def choose_sites(rows, blueprints, full_cost, zero_cost):
    plantation = blueprints["plantation"]
    sites = [
        (row, min(1.0, (zero_cost - int(row["cost"])) / (zero_cost - full_cost)))
        for row in rows
        if row["cost"] and int(row["cost"]) < zero_cost
    ]
    farms = [
        (row, multiplier * plantation["biome_efficiencies"].get(row["biome"].lower(), 0) / 100)
        for row, multiplier in sites
        if plantation["biome_efficiencies"].get(row["biome"].lower(), 0) > 0
    ]
    pair = max(
        ((farm, bakery, farm_yield, bakery_yield)
         for farm, farm_yield in farms
         for bakery, bakery_yield in sites if farm is not bakery),
        key=lambda item: (item[2], item[3]),
        default=None,
    )
    return len(sites), len(farms), pair


def grain_trace(previous, observation, actor, turn):
    report = observation["last_turn"]
    return {
        "turn": turn, "actor": actor, "population": observation["population"],
        "grain_opening": previous["inventory"]["stored"].get("Grain", 0),
        "grain_need": previous["needs_per_turn"].get("Grain", 0),
        "grain_household": report["population_consumed"].get("Grain", 0),
        "grain_bakery": report["production_consumed"].get("Grain", 0),
        "grain_produced": report["produced"].get("Grain", 0),
        "bread_produced": report["produced"].get("Bread", 0),
        "trade_grain": report["trade_received"].get("Grain", 0),
        "construction_consumed": report["project_consumed"],
        "completed": report["completed_projects"],
    }


def replay(bridge, scenario, seed, rows, full_cost, zero_cost, turns):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset(seed)
        choices = {}
        trace = []
        for actor, observation in state.settlement_observations.items():
            blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
            actor_rows = [row for row in rows if int(row["actor"]) == actor]
            free, farms, pair = choose_sites(actor_rows, blueprints, full_cost, zero_cost)
            sites = {}
            if pair:
                for kind, location in zip(CHAIN_BUILDINGS, pair[:2], strict=True):
                    sites[kind] = {
                        "position": {axis: int(location[axis]) for axis in ("x", "y")},
                        "commute": int(location["cost"]),
                        "cost": blueprints[kind]["construction_resources"],
                    }
            choices[actor] = {
                "free": len(actor_rows), "productive": free, "farmland": farms, "sites": sites,
                "opening_stock": observation["inventory"]["stored"],
            }
        for _ in range(turns):
            decisions = []
            opening = state.settlement_observations
            for actor, observation in opening.items():
                actions = []
                sites = choices[actor]["sites"]
                if sites:
                    buildings = {item["building_type"]: item for item in observation["buildings"]}
                    for kind, site in sites.items():
                        if kind in buildings:
                            building = buildings[kind]
                            if building["requested_workers"] != building["max_workers"]:
                                actions.append({
                                    "type": "set_building_workers", "building_id": building["building_id"],
                                    "workers": building["max_workers"],
                                })
                        elif not observation["projects"]:
                            actions.append({"type": "construct", "building_type": kind, "position": site["position"]})
                            break
                decisions.append(SettlementDecision(actor, actions))
            response = environment.step(TurnRequest(state.turn, (), decisions))
            for decision in response.settlement_decisions:
                for result in decision.results:
                    if result["outcome"]["status"] != "applied":
                        raise RuntimeError(f"turn {state.turn + 1}, actor {decision.settlement_id}: {result}")
            state = response.state
            for actor, observation in state.settlement_observations.items():
                if not choices[actor]["sites"]:
                    continue
                row = grain_trace(opening[actor], observation, actor, state.turn)
                buildings = {item["building_type"]: item for item in observation["buildings"]}
                row["buildings"] = {
                    kind: {key: building[key] for key in ("current_workers", "location_productivity")}
                    for kind, building in buildings.items() if kind in CHAIN_BUILDINGS
                }
                trace.append(row)
        return {"sites": choices, "turns": trace}


def replay_active(bridge, scenario, rules, case):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset(case.seed)
        assignments = AssignmentPolicy(
            _seat_profiles(state.nation_observations, case.nation, case.rotation),
            _seat_profiles(state.settlement_observations, case.settlement, case.rotation),
        )
        capitals = _capital_positions(scenario, state.settlement_observations)
        nations, settlements = make_agents(rules, capital_positions=capitals)
        orchestrator = EpisodeOrchestrator(
            environment, assignments, nation_agents=nations, settlement_agents=settlements,
            policy_seed=case.policy_seed,
        )
        trace = []
        while not state.episode_ended:
            previous = state.settlement_observations
            record = orchestrator.run_turn(state)
            if record.result is None or record.outcome_hook_errors:
                raise RuntimeError(f"turn {state.turn}: {record.failure or record.outcome_hook_errors}")
            state = record.result.state
            subsidies = Counter()
            for decision in record.result.nation_decisions:
                for action in decision.results:
                    effect = action["outcome"].get("effect", {})
                    if effect.get("effect") == "subsidy_delivered":
                        subsidies[effect["settlement_id"]] += effect["delivered"].get("Grain", 0)
            for actor, observation in state.settlement_observations.items():
                row = grain_trace(previous[actor], observation, actor, state.turn)
                report = observation["last_turn"]
                row["grain_industry"] = row.pop("grain_bakery")
                row["grain_closing"] = observation["inventory"]["stored"].get("Grain", 0)
                row["grain_tax"] = report["production_tax"].get("Grain", 0)
                row["grain_subsidy"] = subsidies[actor]
                row["trade_grain_reserved"] = report["trade_reserved"].get("Grain", 0)
                row["buildings"] = [
                    {key: building[key] for key in (
                        "building_type", "position", "current_workers", "location_productivity",
                    )}
                    for building in observation["buildings"] if building["building_type"] in CHAIN_BUILDINGS
                ]
                trace.append(row)
        return {"rotation": case.rotation, "policy_seed": case.policy_seed, "turns": trace}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--sites", type=Path, help="A* costs used for the scripted replay")
    parser.add_argument("--active", action="store_true", help="run both active rotations without A* input")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seeds", required=True, type=int, nargs="+")
    parser.add_argument("--turns", type=int, default=500)
    args = parser.parse_args()
    root = Path.cwd()
    if not args.active:
        if args.sites is None:
            parser.error("--sites is required for the scripted replay")
        with args.sites.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    args.output.mkdir(parents=True, exist_ok=True)
    candidate = json.loads((root / "docs/planning/game-balancing/configuration.json").read_text(encoding="utf-8"))
    base = root / "scenarios/game-balancing/generated.toml"
    with TemporaryDirectory(dir=args.output) as directory:
        work = Path(directory)
        candidate_rules = materialize_rules(root, work / "rules", candidate["overrides"])
        for label, rules in (("base", root), ("candidate", candidate_rules)):
            scenario = work / f"{label}.toml"
            materialize_scenario(base, scenario, rules, turn_limit=args.turns)
            if args.active:
                for case in generated_cases(base, args.seeds):
                    result = replay_active(args.bridge, scenario, rules, case)
                    output = args.output / f"{case.seed}-{label}-active-{case.rotation}.json"
                    output.write_text(json.dumps(result), encoding="utf-8")
                continue
            with (rules / "configuration.toml").open("rb") as stream:
                costs = tomllib.load(stream)["economy"]["building_productivity"]
            for seed in args.seeds:
                terrain = [row for row in rows if int(row["seed"]) == seed]
                if not terrain:
                    raise ValueError(f"site costs are missing for seed {seed}")
                result = replay(args.bridge, scenario, seed, terrain,
                                costs["full_productivity_cost"], costs["zero_productivity_cost"], args.turns)
                (args.output / f"{seed}-{label}.json").write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
