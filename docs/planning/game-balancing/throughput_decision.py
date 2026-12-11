"""Apply the preregistered holdout gates and summarize each paired stratum."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean

from ml_brain.balancing.runner import write_json


def paired(pairs, comparator, group):
    def changes(window, field):
        return [
            row["results"]["finalist"][window][field] - row["results"][comparator][window][field]
            for row in pairs
        ]

    checks = {
        "nonfood_mean": (mean(changes("full", "nonfood")), -0.02),
        "nonfood_worst": (min(changes("full", "nonfood")), -0.05),
        "food_loss_share_mean": (-mean(changes("full", "food_loss_share")), -0.05),
    }
    population = [
        row["results"]["finalist"]["final_population"] / max(1, row["results"][comparator]["final_population"])
        if row["results"][comparator]["final_population"] else 1
        for row in pairs
    ]
    checks.update(population_mean=(mean(population), 0.95), population_worst=(min(population), 0.90))
    weakest = {}
    for window in ("full", "tail"):
        food = changes(window, "food")
        index = min(range(len(food)), key=food.__getitem__)
        case = pairs[index]["identity"]["case"]
        weakest[window] = {"seed": case["seed"], "rotation": case["rotation"], "delta": food[index]}
        checks[f"{window}_food_worst"] = (food[index], -0.05)
        if group == "feasible":
            checks[f"{window}_food_mean"] = (mean(food), 0.03)
            for good in ("Grain", "Bread"):
                checks[f"{window}_{good}_mean"] = (mean(changes(window, good)), 0)
    return {
        "deltas": {window: {
            field: mean(changes(window, field)) for field in ("Grain", "Bread", "food", "basket", "nonfood")
        } for window in ("full", "tail")},
        "weakest": weakest,
        "gates": {key: {"observed": value, "minimum": threshold, "pass": value >= threshold - 1e-12}
                  for key, (value, threshold) in checks.items()},
    }


def aggregate(pairs, label):
    results = [row["results"][label] for row in pairs]
    return {
        **{window: {
            field: mean(row[window].get(field, 0) for row in results)
            for field in ("Grain", "Bread", "food", "basket", "nonfood", "population_mean", "trades",
                          "trade_units", "lost", "lost_Grain", "lost_Bread", "food_loss_share", "net_Grain",
                          "net_Bread")
        } for window in ("full", "tail")},
        "final_population": mean(row["final_population"] for row in results),
        "minimum_population": min(row["minimum_population"] for row in results),
        "longest": {
            good: max(row["longest"].get(good, 0) for row in results)
            for good in ("Grain", "Bread", "basket", "fixed_Grain", "fixed_Bread")
        },
        "joint_tail_100": sum(seat.get("joint_tail", 0) == 100 for row in results for seat in row["seats"].values()),
        "any_bread": sum(any(seat.get("turns_Bread", 0) for seat in row["seats"].values()) for row in results),
        "invalid_choices": sum(row["invalid_choices"] for row in results),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = json.loads((args.output / "throughput-validation.json").read_text(encoding="utf-8"))
    groups = defaultdict(list)
    for row in rows:
        groups[row["identity"]["group"]].append(row)
    summary = {}
    for group, pairs in groups.items():
        summary[group] = {
            "pairs": len(pairs),
            "means": {label: aggregate(pairs, label) for label in ("base", "saved", "finalist")},
            "comparisons": {label: paired(pairs, label, group) for label in ("base", "saved")},
        }
    accepted = all(
        gate["pass"] for group in summary.values() for comparison in group["comparisons"].values()
        for gate in comparison["gates"].values()
    )
    write_json(args.output / "throughput-decision.json", {"accepted": accepted, "groups": summary})
    print("Finalist accepted" if accepted else "Finalist rejected")


if __name__ == "__main__":
    main()
