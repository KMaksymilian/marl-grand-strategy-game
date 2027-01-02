"""Export physical settlement comparisons and locate the first adverse divergence."""
import argparse
import csv
import json
from pathlib import Path
from ml_brain.scripts.flat_marl_eval import SCENARIOS, stats
from ml_brain.training import batch


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def trace(path, actor):
    with path.open(encoding="utf8") as stream:
        return [r for line in stream if (r := json.loads(line))["id"] == actor]


def adjacent_settlements(variant, seed):
    with batch.environment(batch.Plan(scenario=str(SCENARIOS / f"{variant}.toml"))) as env:
        opening = env.reset(seed)
    tiles = {(t["position"]["x"], t["position"]["y"]): i
             for i, obs in opening.settlement_observations.items() for t in obs["territory"]
             if t["elevation"] != "ocean"}
    adjacent = {i: set() for i in opening.settlement_observations}
    for (x, y), i in tiles.items():
        for pos in ((x+1, y), (x, y+1)):
            j = tiles.get(pos)
            if j is not None and j != i:
                adjacent[i].add(j)
                adjacent[j].add(i)
    return adjacent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    paired = load(args.root / "paired-results.json")
    group_fields = ("variant", "arm", "policy", "n", "mean", "median", "minimum", "maximum", "spread", "worst_ids")
    with (args.root / "groups.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, group_fields)
        writer.writeheader()
        for arm in paired:
            for label, metrics in {"joint": arm["aggregate"], **arm["groups"]}.items():
                writer.writerow(dict(variant=arm["variant"], arm=arm["arm"], policy=label, **metrics))
    mixed = []
    for variant in sorted({arm["variant"] for arm in paired}):
        baseline = load(args.root / "test" / variant / "reference.json")
        adjacent = adjacent_settlements(variant, baseline["identity"]["world_seed"])
        for arm in paired:
            if arm["variant"] != variant or not arm["arm"].startswith("mixed_"):
                continue
            rows = arm["settlements"]
            learned = {r["id"] for r in rows if r["policy"] == "selected"}
            neighbours = [r for r in rows if r["id"] not in learned and adjacent[r["id"]] & learned]
            mixed.append(dict(variant=variant, arm=arm["arm"], selected=stats(
                [r for r in rows if r["id"] in learned]), reference_neighbour_ids=[r["id"] for r in neighbours],
                reference_neighbours=stats(neighbours) if neighbours else None))
    (args.root / "mixed-neighbours.json").write_text(json.dumps(mixed, indent=2), encoding="utf8")
    fields = ("variant", "arm", "id", "policy", "welfare", "reference_welfare", "delta",
              "wood_shortage", "bread_shortage", "wood_production", "population", "transfers",
              "rejected", "fallbacks", "production", "periods")
    with (args.root / "settlements.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fields)
        writer.writeheader()
        for arm in paired:
            for r in arm["settlements"]:
                writer.writerow(dict(r, variant=arm["variant"], arm=arm["arm"],
                                     wood_production=r["production"].get("Wood", 0),
                                     production=json.dumps(r["production"]), periods=json.dumps(r["periods"])))
    losing = [(r["delta"], arm["variant"], r["id"], arm["arm"], "reference")
              for arm in paired for r in arm["settlements"] if r["policy"] == "selected" and r["delta"] < 0]
    source_losses = []
    for arm in paired:
        if arm["arm"] == "single":
            rival = next(item for item in paired if item["variant"] == arm["variant"] and item["arm"] == "single_source")
            delta = arm["settlements"][0]["welfare"] - rival["settlements"][0]["welfare"]
            if delta < 0:
                source_losses.append((delta, arm["variant"], 0, "single", "single_source"))
    def event(pair):
        return {name:{k:r[k] for k in ("turn", "actions", "results", "welfare_open", "welfare",
                                      "missing", "produced", "population")}
                for name,r in zip(("model","reference"), pair)}
    diagnoses = []
    for cases in (losing, source_losses):
        if cases:
            delta, variant, actor, policy, opponent = min(cases)
            folder = args.root / "test" / variant
            pairs = list(zip(trace(folder / f"{policy}.jsonl", actor),
                             trace(folder / f"{opponent}.jsonl", actor), strict=True))
            diagnoses.append(dict(variant=variant, settlement=actor, policy=policy, opponent=opponent, final_delta=delta,
                first_different_packet=next((event(p) for p in pairs if p[0]["actions"] != p[1]["actions"]), None),
                first_lower_welfare=next(event(p) for p in pairs if p[0]["welfare"] < p[1]["welfare"])))
    (args.root / "first-loss.json").write_text(json.dumps(diagnoses, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
