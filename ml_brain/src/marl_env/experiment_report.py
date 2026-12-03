"""Reproduce comparison tables and figures from complete evaluation artifacts."""

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .experiment_artifacts import validate_artifacts
from .experiment_protocol import ExperimentProtocol, RunSpec, load_protocol


_AVERAGED = frozenset(("reward", "fulfillment", "fixed_basket_fulfillment", "happiness"))
_TOTALLED = frozenset(("submitted_actions", "rejected_actions", "market_trade_count",
                       "market_trade_units"))


@dataclass(frozen=True)
class Summary:
    scenario: str
    strategy: str
    split: str
    metric: str
    material: str
    n: int
    mean: float
    sample_stddev: float | None


def _read_episode(path: Path, run: RunSpec) -> tuple[dict[tuple[str, str], float], list[dict]]:
    averages = defaultdict(list)
    totals = defaultdict(float)
    population_change = 0.0
    examples = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            metric, material = row["metric"], row["material"]
            turn = int(row["turn"])
            value = float(row["value"])
            if not math.isfinite(value):
                raise ValueError(f"{run.run_id}: non-finite value for {metric} on turn {turn}")
            if metric in _AVERAGED:
                # Each turn contributes one mean, even if the number of reporting settlements changes.
                averages[metric, material, turn].append(value)
            if metric in _TOTALLED:
                totals[metric, material] += value
            if metric in ("market_trade_units", "rejected_actions") and value > (
                examples.get(metric, {}).get("value", 0)
            ):
                examples[metric] = {
                    "run_id": run.run_id, "scenario": run.scenario_id, "strategy": run.strategy_id,
                    "evaluation_seed": run.seed, "training_seed": run.training_seed,
                    "turn": turn, "metric": metric, "material": material, "value": value,
                    "settlement_id": row["settlement_id"] or None,
                }
            if metric == "opening_population" and turn == 1:
                population_change -= value
            if metric == "closing_population" and turn == run.horizon:
                population_change += value

    per_turn = defaultdict(list)
    for (metric, material, _), values in averages.items():
        per_turn[metric, material].append(statistics.fmean(values))
    for metric in _TOTALLED - {"market_trade_units"}:
        totals.setdefault((metric, ""), 0)
    submitted = totals["submitted_actions", ""]
    if submitted:
        totals["rejection_rate", ""] = totals["rejected_actions", ""] / submitted
    totals["population_change", ""] = population_change
    means = {key: statistics.fmean(values) for key, values in per_turn.items()}
    return {**totals, **means}, list(examples.values())


def summarize(
    artifacts: Path, protocol: ExperimentProtocol, runs: list[RunSpec],
) -> tuple[list[Summary], list[dict]]:
    problems = validate_artifacts(artifacts, protocol, runs)
    if problems:
        raise ValueError("\n".join(problems))

    groups = defaultdict(list)
    trade_by_group = defaultdict(set)
    examples = {}
    episodes = []
    for run in runs:
        group = run.scenario_id, run.strategy_id, run.split
        metrics, candidates = _read_episode(artifacts / run.run_id / "metrics.csv", run)
        episodes.append((group, metrics))
        trade_by_group[run.scenario_id, run.split].update(
            material for metric, material in metrics if metric == "market_trade_units"
        )
        for item in candidates:
            key = *group, item["metric"]
            if key not in examples or item["value"] > examples[key]["value"]:
                examples[key] = item
    for group, metrics in episodes:
        for material in trade_by_group[group[0], group[2]]:
            metrics.setdefault(("market_trade_units", material), 0)
        for key, value in metrics.items():
            groups[*group, *key].append(value)
    rows = [
        Summary(*key, len(values), statistics.fmean(values),
                statistics.stdev(values) if len(values) > 1 else None)
        for key, values in sorted(groups.items())
    ]
    return rows, [examples[key] for key in sorted(examples)]


def plot(rows: list[Summary], output: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    metrics = (
        ("reward", "Shared reward"), ("fulfillment", "Active need fulfillment"),
        ("fixed_basket_fulfillment", "Fixed-basket fulfillment"),
        ("population_change", "Population change"),
    )
    for metric, label in metrics:
        selected = [row for row in rows if row.metric == metric]
        if not selected:
            continue
        names = [f"{row.scenario} / {row.strategy} (n={row.n})" for row in selected]
        fig, axis = plt.subplots(figsize=(8, max(2.5, len(names) * 0.35 + 1)))
        axis.barh(names, [row.mean for row in selected],
                  xerr=[row.sample_stddev or 0 for row in selected], capsize=3)
        axis.set_xlabel(f"{label} (episode mean ± sample SD across runs)"
                        if metric != "population_change" else
                        "Population change per episode (mean ± sample SD across runs)")
        axis.invert_yaxis()
        fig.tight_layout()
        try:
            fig.savefig(output / f"{metric}.png", dpi=180)
        finally:
            plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--strategy", action="append", help="Limit the report to these strategy IDs")
    args = parser.parse_args()
    try:
        protocol = load_protocol(args.protocol)
        runs = list(protocol.expected_runs(args.split, strategy_ids=args.strategy))
        if not runs:
            raise ValueError("the report requires at least one scheduled run")
        rows, examples = summarize(args.artifacts, protocol, runs)
        args.output.mkdir(parents=True, exist_ok=True)
        with (args.output / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=tuple(Summary.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(vars(row) for row in rows)
        (args.output / "examples.json").write_text(
            json.dumps(examples, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        plot(rows, args.output)
    except (OSError, ValueError, ImportError) as error:
        parser.exit(2, f"{error}\n")
    print(f"Summarized {len(runs)} evaluation runs.")


if __name__ == "__main__":
    main()
