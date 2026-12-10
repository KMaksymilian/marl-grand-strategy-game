"""Export one CSV row per paired episode or frozen control."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path


def compact(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def episode(cohort, rules, policy, row):
    case = row["identity"]["case"]
    metrics = row["metrics"]
    totals = metrics["totals"]
    if metrics["turns"] != case["turns"] or metrics["invariants"]:
        raise ValueError(f"incomplete or invalid episode: {case}")
    for metric in ("choice:timeout", "choice:backend_error"):
        if totals.get(metric, 0):
            raise ValueError(f"{metric} in episode: {case}")
    economies = metrics["economy_by_settlement"]
    waste = Counter()
    zero = repeat = productive = productive_after_zero = staffed_after_zero = 0
    for trail in economies.values():
        projects = sorted(
            (p for p in trail["construction_projects"].values()
             if p["production_building"] and "completed_turn" in p),
            key=lambda p: p["completed_turn"],
        )
        first_zero = None
        for project in projects:
            turn = project["completed_turn"]
            after_first_zero = first_zero is not None and project["queued_turn"] > first_zero
            if project["location_productivity"] == 0:
                zero += 1
                repeat += after_first_zero
                waste.update(project["construction_resources"])
                if first_zero is None:
                    first_zero = turn
            else:
                productive += 1
                productive_after_zero += after_first_zero
                staffed_after_zero += (
                    after_first_zero and str(project["building_id"]) in trail["staffed_buildings"]
                )
    return {
        "cohort": cohort,
        "scenario": case["scenario"].removesuffix(".toml"),
        "rules": rules,
        "seed": case["seed"],
        "rotation": case["rotation"],
        "policy": policy,
        "turns": metrics["turns"],
        "zero_productivity_builds": zero,
        "zero_productivity_builds_after_first": repeat,
        "zero_productivity_cost": compact(dict(waste)),
        "positive_productivity_builds": productive,
        "positive_productivity_builds_after_first_zero": productive_after_zero,
        "staffed_positive_builds_after_first_zero": staffed_after_zero,
        "first_production_turns": compact({a: s["first_production_turn"] for a, s in economies.items()}),
        "production_turns": compact({a: s["production_turns"] for a, s in economies.items()}),
        "bread_turns_after_observed_stockout": compact({
            a: s["production_after_stockout_turns"].get("Bread", 0) for a, s in economies.items()
        }),
        "basket_pct": f"{metrics['fulfillment'] * 100:.6f}",
        "longest_shortage": metrics["longest_severe_shortage_turns"],
        "final_population": sum(s["final_population"] for s in economies.values()),
        "population_pct": f"{metrics['population_ratio'] * 100:.6f}",
        "market_trades": totals.get("market_trades", 0),
        "rejected_commands": totals.get("commands_rejected", 0),
        "sent_commands": totals.get("commands_submitted", 0),
        "invalid_choices": totals.get("choice:invalid_output", 0),
    }


def paired_rows(reference, current):
    if reference["starts"] != current["starts"]:
        raise ValueError("the reports must use the same legal seeds")
    for cohort in ("generated", "authored"):
        for rules in ("base", "candidate"):
            initial = reference[cohort][rules]
            final = current[cohort][rules]
            controls = {name: initial[name] for name in ("passive", "random") if name in initial}
            for index, (old, new) in enumerate(zip(initial["active"], final["active"], strict=True)):
                for key in ("case", "bridge", "rules"):
                    if old["identity"][key] != new["identity"][key]:
                        raise ValueError(f"paired cases disagree on {key}")
                if old["metrics"]["fixed_basket"] != new["metrics"]["fixed_basket"]:
                    raise ValueError("fixed baskets differ")
                yield episode(cohort, rules, "60c56fe", old)
                yield episode(cohort, rules, "current", new)
                for control, rows in controls.items():
                    yield episode(cohort, rules, control, rows[index])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    current = json.loads(args.current.read_text(encoding="utf-8"))
    rows = list(paired_rows(reference, current))
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
