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
from .html_report import write_html


_AVERAGED = frozenset((
    "reward", "fulfillment", "fixed_basket_fulfillment", "happiness", "policy_inference_seconds",
))
_MATERIAL_METRICS = frozenset((
    "demand", "consumed", "produced", "lost", "trade_received", "market_trade_units",
))
_COUNTS = frozenset(("submitted_actions", "rejected_actions", "market_trade_count", "shortage"))
_TOTALLED = _COUNTS | _MATERIAL_METRICS | frozenset((
    "policy_calls", "policy_latency_seconds", "policy_input_tokens", "policy_output_tokens",
    "policy_cost", "policy_api_errors", "policy_invalid_responses", "policy_budget_exhausted",
))
_CURVES = frozenset((
    "reward", "fulfillment", "fixed_basket_fulfillment", "closing_population",
    "rejected_actions", "policy_inference_seconds",
))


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


@dataclass(frozen=True)
class EpisodeCurves:
    run: RunSpec
    metrics: dict[str, list[tuple[int, float]]]


@dataclass(frozen=True)
class ExperimentReport:
    summaries: list[Summary]
    examples: list[dict]
    curves: list[EpisodeCurves]
    runs: list[RunSpec]


def _metric_rows(path: Path):
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            metric, material = row["metric"], row["material"]
            turn = int(row["turn"])
            value = float(row["value"])
            if not math.isfinite(value):
                raise ValueError(f"{path}: non-finite value for {metric} on turn {turn}")
            yield turn, metric, material, value, row["settlement_id"]


def _read_episode(path: Path, run: RunSpec) -> tuple[dict[tuple[str, str], float], list[dict]]:
    averages = defaultdict(list)
    totals = defaultdict(float)
    examples = {}
    for turn, metric, material, value, settlement_id in _metric_rows(path):
        if metric in _AVERAGED:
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
                "settlement_id": settlement_id or None,
            }
        if (metric == "opening_population" and turn == 1) or (
            metric == "closing_population" and turn == run.horizon
        ):
            totals[metric, ""] += value

    per_turn = defaultdict(list)
    for (metric, material, _), values in averages.items():
        per_turn[metric, material].append(statistics.fmean(values))
    for metric in _COUNTS:
        totals.setdefault((metric, ""), 0)
    submitted = totals["submitted_actions", ""]
    if submitted:
        totals["rejection_rate", ""] = totals["rejected_actions", ""] / submitted
    totals["population_change", ""] = totals["closing_population", ""] - totals["opening_population", ""]
    totals["trade_volume", ""] = sum(
        value for (metric, _), value in totals.items() if metric == "market_trade_units"
    )
    calls = totals.get(("policy_calls", ""))
    if calls and ("policy_latency_seconds", "") in totals:
        totals["policy_latency_per_call_seconds", ""] = totals["policy_latency_seconds", ""] / calls
    means = {key: statistics.fmean(values) for key, values in per_turn.items()}
    return {**totals, **means}, list(examples.values())


def _episode_curves(path: Path, run: RunSpec) -> EpisodeCurves:
    samples = defaultdict(list)
    for turn, metric, _, value, _ in _metric_rows(path):
        if metric in _CURVES:
            samples[metric, turn].append(value)
    series = defaultdict(list)
    for (metric, turn), values in sorted(samples.items()):
        value = sum(values) if metric == "closing_population" else statistics.fmean(values)
        series[metric].append((turn, value))
    return EpisodeCurves(run, dict(series))


def _rejections_at(trace: Path, turn: int) -> list[dict]:
    if not trace.exists():
        return []
    with trace.open(encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            if record["turn"] != turn:
                continue
            rejections = []
            for settlement_id, results in record["outcomes"].items():
                actions = record["actions"].get(settlement_id, ())
                for result in results:
                    outcome = result["outcome"]
                    if outcome["status"] == "rejected":
                        index = result["index"]
                        rejections.append({
                            "settlement_id": settlement_id,
                            "action": actions[index] if 0 <= index < len(actions) else result["kind"],
                            "error": outcome["error"],
                        })
            return rejections
    return []


def build_report(
    artifacts: Path, protocol: ExperimentProtocol, runs: list[RunSpec],
) -> ExperimentReport:
    if not runs:
        raise ValueError("the report requires at least one scheduled run")
    problems = validate_artifacts(artifacts, protocol, runs)
    if problems:
        raise ValueError("\n".join(problems))

    groups = defaultdict(list)
    material_metrics = defaultdict(set)
    examples = {}
    episodes = defaultdict(list)
    for run in runs:
        group = run.scenario_id, run.strategy_id, run.split
        metrics, candidates = _read_episode(artifacts / run.run_id / "metrics.csv", run)
        episodes[group].append((run, metrics))
        material_metrics[run.scenario_id, run.split].update(
            key for key in metrics if key[0] in _MATERIAL_METRICS
        )
        for item in candidates:
            key = *group, item["metric"]
            if key not in examples or item["value"] > examples[key]["value"]:
                examples[key] = item
    curves = []
    for (scenario, strategy, split), records in sorted(episodes.items()):
        median_reward = statistics.median(metrics["reward", ""] for _, metrics in records)
        representative, _ = min(records, key=lambda record: abs(record[1]["reward", ""] - median_reward))
        curves.append(_episode_curves(artifacts / representative.run_id / "metrics.csv", representative))
        for _, metrics in records:
            for key in material_metrics[scenario, split]:
                metrics.setdefault(key, 0)
            for key, value in metrics.items():
                groups[scenario, strategy, split, *key].append(value)
    rows = [
        Summary(*key, len(values), statistics.fmean(values),
                statistics.stdev(values) if len(values) > 1 else None)
        for key, values in sorted(groups.items())
    ]
    selected_examples = [examples[key] for key in sorted(examples)]
    for example in selected_examples:
        if example["metric"] == "rejected_actions":
            trace = artifacts / example["run_id"] / "decisions.jsonl"
            example["rejections"] = _rejections_at(trace, example["turn"])
    return ExperimentReport(rows, selected_examples, curves, runs)


def summarize(
    artifacts: Path, protocol: ExperimentProtocol, runs: list[RunSpec],
) -> tuple[list[Summary], list[dict]]:
    report = build_report(artifacts, protocol, runs)
    return report.summaries, report.examples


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
        report = build_report(args.artifacts, protocol, runs)
        args.output.mkdir(parents=True, exist_ok=True)
        with (args.output / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=tuple(Summary.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(vars(row) for row in report.summaries)
        (args.output / "examples.json").write_text(
            json.dumps(report.examples, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        write_html(args.output / "report.html", report, args.output / "comparison.csv")
        try:
            plot(report.summaries, args.output)
        except ModuleNotFoundError as error:
            if error.name != "matplotlib":
                raise
    except (OSError, ValueError, ImportError, csv.Error) as error:
        parser.exit(2, f"{error}\n")
    print(f"Summarized {len(runs)} evaluation runs.")


if __name__ == "__main__":
    main()
