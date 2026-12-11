"""Reproduce the staffed settlement and select a single trial before holdout."""

import argparse
import csv
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from ml_brain import DualRoleEnvironment
from ml_brain.balancing.policies import _efficiency
from ml_brain.balancing.parameters import materialize_rules, rules_digest, write_toml
from ml_brain.balancing.runner import digest_file, write_json
from ml_brain.contracts import TurnRequest


FOOD = ("Grain", "Bread")
BIOMES = {"grassland": 0.45, "forest": 0.55}
TRIALS = {
    "yield-115": {"yield": 115},
    "yield-137": {"yield": 137},
    "yield-150": {"yield": 150},
    "grass-90": {"grass": 90},
    "forest-85": {"forest": 85},
    "forest-93": {"forest": 93},
    "input-40": {"input": 40},
    "output-53": {"output": 53},
    "mix-137": {"yield": 137, "forest": 90, "input": 40},
    "mix-150": {"yield": 150, "forest": 90, "input": 40},
    "mix-output": {"yield": 150, "forest": 93, "output": 53},
}
KEYS = {
    "yield": ("buildings", 0, "behaviors", 0, "recipes", 0, "outputs", "grain"),
    "grass": ("buildings", 0, "biome_efficiencies", "grassland"),
    "forest": ("buildings", 0, "biome_efficiencies", "forest"),
    "input": ("buildings", 13, "behaviors", 0, "recipes", 0, "inputs", "grain"),
    "output": ("buildings", 13, "behaviors", 0, "recipes", 0, "outputs", "bread"),
}


def overrides(trial):
    return {
        "buildings.toml:" + json.dumps(KEYS[key], separators=(",", ":")): value
        for key, value in TRIALS[trial].items()
    }


def references(root, scratch):
    config = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    if config["version"] != 1 or config["source_rules"] != rules_digest(root):
        raise ValueError("the saved candidate does not match the baseline rules")
    return {
        "base": materialize_rules(root, scratch / "base", {}),
        "saved": materialize_rules(root, scratch / "saved", config["overrides"]),
    }


def controlled_scenario(path, rules, moisture):
    # Same opening and fully staffed buildings as staffing_chain_probe.
    start = {
        "population": 108, "warehouse_capacity_display_units": 2700,
        "materials_display_units": {"wood": 1300, "grain": 250, "bread": 110, "beer": 300},
    }
    buildings = [
        {"id": 1, "blueprint": "plantation", "position": {"x": 1, "y": 0}, "workers": 25},
        {"id": 2, "blueprint": "bakery", "position": {"x": 2, "y": 1}, "workers": 25},
    ]
    write_toml(path, {
        "seed": 2026, "turn_limit": 40, "rules_directory": rules.resolve().as_posix(),
        "settlements": [
            {"province": 0, "capital": {"x": 1, "y": 1}, "gold": 40000,
             "start": start, "buildings": buildings},
            {"province": 1, "capital": {"x": 5, "y": 1}, "gold": 40000,
             "start": start, "buildings": []},
        ],
        "map": {"kind": "authored", "province_rows": [[0] * 4 + [1] * 4] * 3,
                "elevation": 0.5, "moisture": moisture},
    })
    return path


def measure(bridge, scenario, biome):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset()
        actor, = (actor for actor, obs in state.settlement_observations.items() if obs["province_id"] == 0)
        opening = state.settlement_observations[actor]
        basket = {good: need for good, need in opening["needs_per_turn"].items() if need > 0}
        fifo = {good: opening["inventory"]["stored"][good] for good in FOOD}
        depleted = {}
        rows = []
        while not state.episode_ended:
            before = state.settlement_observations[actor]
            state = environment.step(TurnRequest(state.turn, (), ())).state
            after = state.settlement_observations[actor]
            report = after["last_turn"]
            if ([building["current_workers"] for building in after["buildings"]] != [25, 25]
                    or after["nation"]["tax_rate"] != 0.10):
                raise ValueError("controlled workforce or tax differs")
            tile, = (tile for tile in after["territory"] if tile["position"] == {"x": 1, "y": 0})
            if _efficiency(tile, {biome: 100}) != 1 or any(
                building["location_productivity"] != 1 for building in after["buildings"]
            ):
                raise ValueError(f"unexpected plantation terrain: {tile}")
            row = {
                "turn": state.turn, "population": after["population"], "population_before": before["population"],
                "tax_rate": after["nation"]["tax_rate"],
            }
            fixed = {}
            for good, need in basket.items():
                fixed[good] = min(1, report["population_consumed"].get(good, 0) / need)
            row["basket"] = mean(fixed.values())
            row["nonfood"] = mean(score for good, score in fixed.items() if good not in FOOD)
            row["lost_total"] = sum(report["lost"].values())
            for good in FOOD:
                demand = before["needs_per_turn"].get(good, 0)
                fields = {
                    field: report[field].get(good, 0)
                    for field in ("produced", "production_tax", "population_consumed", "production_consumed", "lost")
                }
                fields["demand"] = demand
                fields["net"] = fields["produced"] - fields["production_tax"]
                fields["stored"] = after["inventory"]["stored"].get(good, 0)
                previous_remaining = fifo[good]
                fifo[good] = max(0, fifo[good] - fields["population_consumed"] - fields["production_consumed"])
                if previous_remaining and not fifo[good]:
                    depleted[good] = state.turn
                fields["opening_fifo_remaining"] = fifo[good]
                row.update({f"{good}_{field}": value for field, value in fields.items()})
            rows.append(row)
    if any(fifo.values()) or max(depleted.values()) >= 5 or len(rows) != 40:
        raise ValueError("could not measure all trials after opening food depleted")
    return depleted, rows


def summarize(rows):
    result = {
        "nonfood": mean(row["nonfood"] for row in rows),
        "final_population": rows[-1]["population"],
        "food_loss_share": sum(row[f"{good}_lost"] for row in rows for good in FOOD)
        / max(1, sum(row[f"{good}_net"] for row in rows for good in FOOD)),
    }
    for good in FOOD:
        result[good] = sum(row[f"{good}_population_consumed"] for row in rows) / sum(
            row[f"{good}_demand"] for row in rows
        )
    result["food"] = mean(result[good] for good in FOOD)
    return result


def select(summary):
    ranks = []
    for trial, change in TRIALS.items():
        pairs = [(summary[trial][biome], summary["saved"][biome]) for biome in BIOMES]
        if all(
            all(new[good] >= old[good] for good in FOOD) and new["food"] - old["food"] >= 0.03
            and new["nonfood"] - old["nonfood"] >= -0.02
            and new["final_population"] >= 0.95 * old["final_population"]
            and new["food_loss_share"] - old["food_loss_share"] <= 0.05
            for new, old in pairs
        ):
            ranks.append((
                -min(new["food"] - old["food"] for new, old in pairs),
                max(new["food_loss_share"] for new, _ in pairs), len(change), trial,
            ))
    return min(ranks)[-1] if ranks else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    summary, rows, depletion, hashes = {}, [], {}, {}
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        for trial in TRIALS:
            rules[trial] = materialize_rules(rules["saved"], scratch / trial, overrides(trial))
        for label, snapshot in rules.items():
            hashes[label] = rules_digest(snapshot)
            summary[label], depletion[label] = {}, {}
            for biome, moisture in BIOMES.items():
                scenario = controlled_scenario(scratch / f"{label}-{biome}.toml", snapshot, moisture)
                depletion[label][biome], readings = measure(args.bridge, scenario, biome)
                summary[label][biome] = summarize(readings[4:])
                rows.extend({"rules": label, "biome": biome, **row} for row in readings)
    with (args.output / "throughput-controlled.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    finalist = select(summary)
    write_json(args.output / "throughput-selection.json", {
        "finalist": finalist, "summary": summary, "depletion": depletion,
        "rules": hashes, "bridge_sha256": digest_file(args.bridge),
    })
    print(f"Finalist: {finalist}")


if __name__ == "__main__":
    main()
