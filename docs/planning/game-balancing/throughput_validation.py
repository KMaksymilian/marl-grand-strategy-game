"""Scan fresh starts and run locked, paired 500-turn holdout episodes."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack
import csv
from itertools import combinations, product
import json
from pathlib import Path
import re
from statistics import mean
from tempfile import TemporaryDirectory
import tomllib

from ml_brain.balancing import policies, runner
from ml_brain import AssignmentPolicy, EpisodeOrchestrator
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest, write_toml
from ml_brain.environment import BridgeError, DualRoleEnvironment

from .throughput_controlled import FOOD, overrides, references


MAPS = Path("scenarios/game-balancing")
CHAIN = ("logging_camp", "plantation", "bakery")
HOLDOUT_COUNTS = {"feasible": 8, "no_plantation": 4}
TURNS = 500
AUTHORED = ("development", "shortage", "asymmetric", "recovery")


def load_selection(path, rules, scratch):
    selection = json.loads(path.read_text(encoding="utf-8"))
    finalist = selection["finalist"]
    rules["finalist"] = materialize_rules(rules["saved"], scratch / "finalist", overrides(finalist))
    for label, path in rules.items():
        if rules_digest(path) != selection["rules"][finalist if label == "finalist" else label]:
            raise ValueError(f"{label} differs from the frozen selection")
    return finalist


def generated_scenario(source, path, rules, pair):
    data = tomllib.loads(source.read_text(encoding="utf-8"))
    data["rules_directory"] = rules.resolve().as_posix()
    for seat, province in zip(data["settlements"], pair, strict=True):
        seat["province"] = province
    write_toml(path, data)
    return path


def site_quality(state):
    if len(state.settlement_observations) != 2 or len(state.nation_observations) != 2:
        raise ValueError("unexpected generated starting seats")
    result = {}
    for obs in state.settlement_observations.values():
        tiles = obs["territory"]
        buildable = [tile for tile in tiles if tile["buildable"]]
        if any("commute_multiplier" not in tile for tile in buildable):
            raise ValueError("bridge does not expose exact commute on buildable tiles")
        deposits = {tile.get("deposit") for tile in tiles if tile["elevation"] != "ocean"}
        blueprints = {entry["building_type"]: entry for entry in obs["building_types"]}
        sites = {
            kind: [
                policies._position(tile) for tile in buildable
                if (tile["commute_multiplier"] or 0) > 0
                and policies._best_site([tile], blueprints[kind], deposits, None)
            ]
            for kind in CHAIN
        }
        result[str(obs["province_id"])] = {
            "productive_sites": {kind: len(sites[kind]) for kind in CHAIN},
            "distinct_chain": next((positions for positions in product(*sites.values())
                                    if len(set(positions)) == len(CHAIN)), None),
        }
    return result


def classify(sites):
    if all(seat["distinct_chain"] for seat in sites.values()):
        return "feasible"
    if any(not seat["productive_sites"]["plantation"] for seat in sites.values()):
        return "no_plantation"
    return "intermediate"


def try_reset(environment, seed):
    try:
        return environment.reset(seed), None
    except BridgeError as error:
        match = re.search(r"NoCapitalSite\((\d+)\)$", str(error))
        if match is None:
            raise
        return None, int(match[1])


def scan(bridge, rules, scratch):
    source = MAPS / "generated.toml"
    province_count = tomllib.loads(source.read_text(encoding="utf-8"))["map"]["province_count"]
    pairs = list(combinations(range(province_count), 2))
    selected, counts, attempts = [], Counter(), []
    with ExitStack() as stack:
        environments = {
            pair: stack.enter_context(DualRoleEnvironment(bridge, generated_scenario(
                source, scratch / f"scan-{pair[0]}-{pair[1]}.toml", rules["base"], pair,
            )))
            for pair in pairs
        }
        for seed in range(30000, 31000):
            for pair, environment in environments.items():
                state, failure = try_reset(environment, seed)
                attempt = {"seed": seed, "provinces": pair, "failed_capital": failure}
                attempts.append(attempt)
                if state is None:
                    continue
                quality = site_quality(state)
                group = classify(quality)
                attempt["geometry"] = group
                if counts[group] >= HOLDOUT_COUNTS.get(group, 0):
                    continue
                audits = {"base": quality}
                for label in ("saved", "finalist"):
                    scenario = generated_scenario(
                        source, scratch / f"audit-{label}-{seed}-{pair[0]}-{pair[1]}.toml", rules[label], pair,
                    )
                    with DualRoleEnvironment(bridge, scenario) as other:
                        audited, failed_capital = try_reset(other, seed)
                        audits[label] = site_quality(audited) if audited else {"failed_capital": failed_capital}
                attempt["audit_failures"] = {
                    label: value["failed_capital"] for label, value in audits.items() if "failed_capital" in value
                }
                if attempt["audit_failures"] or any(classify(value) != group for value in audits.values()):
                    continue
                selected.append({"group": group, "seed": seed, "provinces": pair, "opening_sites": audits})
                counts[group] += 1
                break
            if counts == HOLDOUT_COUNTS:
                return {"selected": selected, "attempts": attempts}
    raise ValueError(f"fresh seed range exhausted: {counts}")


class Measurements:
    def __init__(self, opening):
        self.basket = {
            actor: {good: qty for good, qty in obs["needs_per_turn"].items() if qty > 0}
            for actor, obs in opening.settlement_observations.items()
        }
        self.windows = {"full": Counter(), "tail": Counter()}
        self.streaks = {actor: Counter() for actor in self.basket}
        self.seats = {actor: Counter() for actor in self.basket}
        self.longest = Counter()
        self.minimum = sum(obs["population"] for obs in opening.settlement_observations.values())

    def collect(self, before, state):
        total = Counter()
        for actor, basket in self.basket.items():
            obs = state.settlement_observations.get(actor)
            prior = before.settlement_observations.get(actor)
            report = obs["last_turn"] if obs else {}
            consumed = report.get("population_consumed", {})
            demands = prior["needs_per_turn"] if prior else basket
            fixed = {good: min(1, consumed.get(good, 0) / qty) for good, qty in basket.items()}
            score = {"basket": mean(fixed.values()) if fixed else 0}
            score.update({f"fixed_{good}": fixed[good] for good in FOOD if good in fixed})
            other = [value for good, value in fixed.items() if good not in FOOD]
            if other:
                total["nonfood"] += mean(other)
                total["nonfood_samples"] += 1
            for good in FOOD:
                demand = demands.get(good, 0)
                if demand:
                    quantity = min(consumed.get(good, 0), demand)
                    score[good] = quantity / demand
                    total[f"demand_{good}"] += demand
                    total[f"covered_{good}"] += quantity
            for key, value in score.items():
                streak = (self.streaks[actor][key] + 1) if value < 0.5 else 0
                self.streaks[actor][key] = streak
                self.longest[key] = max(self.longest[key], streak)
            for good in set(FOOD) - score.keys():
                self.streaks[actor][good] = 0
            total["basket"] += score["basket"]
            total["seats"] += 1
            total["population_sum"] += obs["population"] if obs else 0
            total["trades"] += report.get("market_trades", 0)
            total["trade_units"] += sum(report.get("market_trade_units", {}).values())
            total["lost"] += sum(report.get("lost", {}).values())
            total["net_produced"] += sum(report.get("produced", {}).values()) - sum(
                report.get("production_tax", {}).values()
            )
            seat = self.seats[actor]
            net = {}
            for good in FOOD:
                net[good] = report.get("produced", {}).get(good, 0) - report.get("production_tax", {}).get(good, 0)
                total[f"net_{good}"] += net[good]
                total[f"lost_{good}"] += report.get("lost", {}).get(good, 0)
                if net[good] > 0:
                    seat.setdefault(f"first_{good}", state.turn)
                    seat[f"turns_{good}"] += 1
            if all(net[good] > 0 for good in FOOD):
                seat["joint_turns"] += 1
                if state.turn > TURNS - 100:
                    seat["joint_tail"] += 1
            if prior and not any(b["building_type"] == "bakery" for b in prior["buildings"]):
                seat["no_bakery"] += 1
                blueprint = next(b for b in prior["building_types"] if b["building_type"] == "bakery")
                if any(prior["inventory"]["stored"].get(good, 0) < qty
                       for good, qty in blueprint["construction_resources"].items()):
                    seat["no_bakery_stock_below_cost"] += 1
        self.minimum = min(self.minimum, total["population_sum"])
        self.windows["full"].update(total)
        if state.turn > TURNS - 100:
            self.windows["tail"].update(total)

    def summary(self, state):
        result = {
            "final_population": sum(obs["population"] for obs in state.settlement_observations.values()),
            "minimum_population": self.minimum,
            "longest": dict(self.longest),
            "seats": self.seats,
            "final_food_stock": {
                good: sum(obs["inventory"]["stored"].get(good, 0)
                          for obs in state.settlement_observations.values()) for good in FOOD
            },
        }
        for name, window in self.windows.items():
            result[name] = {
                **window,
                "basket": window["basket"] / max(1, window["seats"]),
                "nonfood": window["nonfood"] / max(1, window["nonfood_samples"]),
                "population_mean": window["population_sum"] / (TURNS if name == "full" else 100),
                "food_loss_share": sum(window[f"lost_{good}"] for good in FOOD)
                / max(1, sum(window[f"net_{good}"] for good in FOOD)),
            }
            for good in FOOD:
                result[name][good] = window[f"covered_{good}"] / max(1, window[f"demand_{good}"])
            result[name]["food"] = mean(result[name][good] for good in FOOD)
        return result


def opening_id(opening):
    # Building blueprints and trade limits legitimately differ with the rules.
    fields = ("province_id", "territory", "population", "needs_per_turn", "inventory", "buildings", "nation")
    return runner.digest_json({
        "nations": opening.nation_observations,
        "settlements": {
            actor: {key: observation[key] for key in fields}
            for actor, observation in opening.settlement_observations.items()
        },
    })


def episode(bridge, scenario, rules, case):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset(case.seed)
        if state.turn != 0 or state.turn_limit != TURNS:
            raise ValueError(f"invalid opening for {case.identity}")
        opening = opening_id(state)
        capitals = runner._capital_positions(scenario, state.settlement_observations)
        nations, settlements = policies.make_agents(rules, capital_positions=capitals)
        assignments = AssignmentPolicy(
            runner._seat_profiles(state.nation_observations, case.nation, case.rotation),
            runner._seat_profiles(state.settlement_observations, case.settlement, case.rotation),
            {"nation": "balanced", "settlement": "balanced"},
        )
        agent = EpisodeOrchestrator(
            environment, assignments, nation_agents=nations, settlement_agents=settlements,
            policy_seed=case.policy_seed,
        )
        readings = Measurements(state)
        invalid = 0
        while not state.episode_ended:
            record = agent.run_turn(state)
            if record.result is None or record.outcome_hook_errors or any(
                choice.status not in {"submitted", "abstain", "invalid_output"} for choice in record.intent.choices
            ):
                raise RuntimeError(f"{case.identity}, turn {state.turn}: {record.failure or record.intent.choices}")
            invalid += sum(choice.status == "invalid_output" for choice in record.intent.choices)
            readings.collect(state, record.result.state)
            state = record.result.state
        if state.turn != TURNS:
            raise ValueError(f"{case.identity} ended at {state.turn}")
        return {
            "opening": opening,
            "assignments": {"nation": dict(assignments.nation), "settlement": dict(assignments.settlement)},
            "invalid_choices": invalid,
            **readings.summary(state),
        }


def triplet(bridge, output, rules, identity, item):
    group, case, provinces = item
    metadata = {**identity, "case": case.identity, "group": group, "provinces": provinces}
    path = output / "runs" / (runner.digest_json(metadata) + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    with TemporaryDirectory(dir=output) as directory:
        results = {}
        for label, rules_path in rules.items():
            dest = Path(directory) / f"{label}.toml"
            if provinces:
                scenario = generated_scenario(case.scenario, dest, rules_path, provinces)
            else:
                scenario = materialize_scenario(case.scenario, dest, rules_path, turn_limit=TURNS)
            results[label] = episode(bridge, scenario, rules_path, case)
    if any(results[label][key] != results["base"][key]
           for key in ("opening", "assignments") for label in ("saved", "finalist")):
        raise ValueError(f"opening or assignments differ in {metadata}")
    result = {"identity": metadata, "results": results}
    runner.write_json(path, result)
    return result


def cases(manifest):
    for row in manifest["selected"]:
        for rotation in range(2):
            yield row["group"], runner.Case(
                MAPS / "generated.toml", row["seed"], TURNS, ("balanced", "diplomacy"),
                ("balanced", "trade"), rotation,
            ), row["provinces"]
    for name in AUTHORED:
        for seed, rotation in product((31001, 31007), range(2)):
            nation, settlement, policy_seed = (("military", "defense"), ("balanced", "expansion"), 31)
            if name in ("development", "shortage"):
                nation, settlement, policy_seed = (("balanced", "diplomacy"), ("economy", "trade"), 17)
            yield name, runner.Case(MAPS / f"{name}.toml", seed, TURNS, nation, settlement, rotation, policy_seed), None


def export(output, rows):
    fields = ("Grain", "Bread", "food", "basket", "nonfood", "population_mean", "trades", "trade_units",
              "lost", "net_produced", "lost_Grain", "lost_Bread", "net_Grain", "net_Bread", "food_loss_share")
    flat = []
    for row in rows:
        identity = row["identity"]
        case = identity["case"]
        for label, result in row["results"].items():
            flat.append({
                "group": identity["group"], "scenario": case["scenario"], "seed": case["seed"],
                "provinces": identity["provinces"] or "", "rotation": case["rotation"],
                "policy_seed": case["policy_seed"], "rules": label, "opening": result["opening"],
                **{f"{window}_{key}": result[window].get(key, 0)
                   for window in ("full", "tail") for key in fields},
                "final_population": result["final_population"], "minimum_population": result["minimum_population"],
                "longest_grain": result["longest"].get("Grain", 0),
                "longest_bread": result["longest"].get("Bread", 0),
                "longest_basket": result["longest"].get("basket", 0),
                "longest_fixed_grain": result["longest"].get("fixed_Grain", 0),
                "longest_fixed_bread": result["longest"].get("fixed_Bread", 0),
                "final_food_stock": json.dumps(result["final_food_stock"], sort_keys=True),
                "seats": json.dumps(result["seats"], sort_keys=True),
                "invalid_choices": result["invalid_choices"],
            })
    with (output / "throughput-pairs.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=flat[0], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(flat)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scan-only", action="store_true")
    parser.add_argument("--starts", type=Path, help="reuse a previously scanned manifest")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        finalist = load_selection(args.selection, rules, scratch)
        if args.starts:
            manifest = json.loads(args.starts.read_text(encoding="utf-8"))
            if manifest["finalist"] != finalist:
                raise ValueError("manifest was scanned for a different finalist")
        else:
            manifest = {"finalist": finalist, **scan(args.bridge, rules, scratch)}
            runner.write_json(args.output / "throughput-starts.json", manifest)
        print(f"Selected {len(manifest['selected'])} maps after {len(manifest['attempts'])} baseline resets", flush=True)
        if args.scan_only:
            return
        implementation = runner.Experiment(args.bridge, args.output, args.workers)
        identity = {
            "bridge": implementation.bridge_digest, "policy": implementation.implementation,
            "study": runner.digest_file(Path(__file__)),
            "rules": {label: rules_digest(path) for label, path in rules.items()}, "finalist": finalist,
        }
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            tasks = [pool.submit(triplet, args.bridge, args.output, rules, identity, item)
                     for item in cases(manifest)]
            for count, future in enumerate(as_completed(tasks), 1):
                future.result()
                if count % 4 == 0:
                    print(f"Completed {count}/{len(tasks)} matched triplets", flush=True)
            results = [future.result() for future in tasks]
    export(args.output, results)
    runner.write_json(args.output / "throughput-validation.json", results)


if __name__ == "__main__":
    main()
