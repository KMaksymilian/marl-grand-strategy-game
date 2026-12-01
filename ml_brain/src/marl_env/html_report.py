"""Render a portable evaluation dashboard with the Python standard library."""

import base64
import json
from collections import defaultdict
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .experiment_report import ExperimentReport


_METRICS = {
    "reward": "Mean reward",
    "fulfillment": "Active need fulfillment",
    "fixed_basket_fulfillment": "Fixed-basket fulfillment",
    "opening_population": "Starting population",
    "closing_population": "Closing population",
    "population_change": "Population change",
    "trade_volume": "Trade volume (storage units)",
    "market_trade_units": "Traded amount (storage units)",
    "market_trade_count": "Market trades",
    "trade_received": "Trade received (storage units)",
    "submitted_actions": "Submitted actions",
    "rejected_actions": "Rejected actions",
    "rejection_rate": "Rust rejection rate",
    "shortage": "Settlement turns with shortages",
    "policy_inference_seconds": "Decision time (s/turn)",
    "policy_calls": "Model calls",
    "policy_latency_seconds": "Total model call time (s)",
    "policy_latency_per_call_seconds": "Model latency (s/call)",
    "policy_input_tokens": "Input tokens",
    "policy_output_tokens": "Output tokens",
    "policy_cost": "Estimated model cost",
    "policy_api_errors": "API errors",
    "policy_invalid_responses": "Invalid model responses",
    "policy_budget_exhausted": "Skipped decisions after budget",
}
_OVERVIEW = (
    "reward", "fulfillment", "fixed_basket_fulfillment", "population_change",
    "trade_volume", "rejection_rate", "policy_inference_seconds",
)
_MODEL = (
    "policy_calls", "policy_latency_per_call_seconds", "policy_input_tokens",
    "policy_output_tokens", "policy_cost", "policy_api_errors",
    "policy_invalid_responses", "policy_budget_exhausted",
)
_CURVES = (
    ("reward", "Shared reward"),
    ("fulfillment", "Active need fulfillment"),
    ("fixed_basket_fulfillment", "Fixed-basket fulfillment"),
    ("closing_population", "Population"),
    ("rejected_actions", "Rejected actions"),
    ("policy_inference_seconds", "Decision time (s)"),
)
_RATIOS = frozenset(("fulfillment", "fixed_basket_fulfillment", "rejection_rate"))
_COLORS = ("#157a6e", "#4759b8", "#a34525", "#8a3385", "#376f9d", "#766524", "#556075")


def _label(metric: str) -> str:
    return _METRICS.get(metric, metric.replace("_", " ").capitalize())


def _number(value: float | None, metric: str = "") -> str:
    if value is None:
        return "—"
    if metric in _RATIOS:
        return f"{value:.1%}"
    if value and abs(value) < 0.0001:
        return f"{value:.2e}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _table(headers, rows) -> str:
    head = "".join(f"<th scope='col'>{escape(str(value))}</th>" for value in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>"
        for row in rows
    )
    return f"<div class='table-scroll' tabindex='0'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _comparison(report: "ExperimentReport", metrics: tuple[str, ...]) -> str:
    groups = defaultdict(dict)
    for row in report.summaries:
        if not row.material:
            groups[row.scenario, row.strategy, row.split][row.metric] = row
    headers = ("Scenario", "Strategy", "Split", "Episodes", *map(_label, metrics))
    rows = []
    for (scenario, strategy, split), values in sorted(groups.items()):
        measurements = [
            _number(values[metric].mean, metric) if metric in values else "—"
            for metric in metrics
        ]
        rows.append((scenario, strategy, split, values["reward"].n, *measurements))
    return _table(headers, rows)


def _chart_sections(report: "ExperimentReport") -> tuple[str, dict]:
    groups = defaultdict(list)
    for curve in report.curves:
        groups[curve.run.scenario_id, curve.run.split].append(curve)
    markup = []
    chart_data = {}
    for (scenario, split), curves in sorted(groups.items()):
        markup.append(f"<h3>{escape(scenario)} <span class='muted'>{escape(split)}</span></h3>")
        legend = "".join(
            f"<span><i style='background:{_COLORS[index % len(_COLORS)]}'></i>"
            f"{escape(curve.run.strategy_id)} · eval {curve.run.seed}"
            f"{f', train {curve.run.training_seed}' if curve.run.training_seed is not None else ''}</span>"
            for index, curve in enumerate(curves)
        )
        markup.append(f"<div class='legend'>{legend}</div><div class='chart-grid'>")
        for metric, title in _CURVES:
            series = [
                {"name": curve.run.strategy_id, "points": curve.metrics[metric],
                 "color": _COLORS[index % len(_COLORS)]}
                for index, curve in enumerate(curves) if metric in curve.metrics
            ]
            if not series:
                continue
            chart_id = f"chart-{len(chart_data)}"
            chart_data[chart_id] = {"series": series, "metric": metric}
            markup.append(
                f"<figure><figcaption>{escape(title)}</figcaption>"
                f"<canvas id='{chart_id}' role='img' aria-label='{escape(title, quote=True)} by turn' "
                f"tabindex='0'>{escape(title)} by turn</canvas><output>Turn values</output></figure>"
            )
        markup.append("</div>")
    return "".join(markup), chart_data


def _examples(report: "ExperimentReport") -> str:
    if not report.examples:
        return "<p class='muted'>No trades or rejected actions in these runs.</p>"
    cards = []
    for item in report.examples:
        if item["metric"] == "market_trade_units":
            title = f"{_number(item['value'])} {item['material']} traded"
            detail = f"Settlement {item['settlement_id']} · storage units"
            details = f"<p>{escape(detail)}</p>"
        else:
            title = f"{_number(item['value'])} rejected actions"
            entries = []
            for rejection in item.get("rejections", [])[:5]:
                reason = rejection["error"]
                action = rejection["action"]
                if isinstance(action, dict):
                    action = action.get("type", json.dumps(action, ensure_ascii=False))
                if isinstance(reason, dict):
                    reason = reason.get("reason", json.dumps(reason, ensure_ascii=False))
                entries.append(
                    f"<li>Settlement {escape(str(rejection['settlement_id']))} · "
                    f"<code>{escape(str(action))}</code> · {escape(str(reason))}</li>"
                )
            details = "<ul>" + "".join(entries) + "</ul>" if entries else ""
        cards.append(
            f"<article><p class='muted'>{escape(item['scenario'])} / {escape(item['strategy'])}</p>"
            f"<h3>{escape(title)}</h3><p>Turn {item['turn']} · eval seed {item['evaluation_seed']}</p>"
            f"{details}<small>{escape(item['run_id'])}</small></article>"
        )
    return "<div class='examples'>" + "".join(cards) + "</div>"


def write_html(path: Path, report: "ExperimentReport", csv_path: Path) -> None:
    charts, chart_data = _chart_sections(report)
    data = json.dumps(chart_data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    csv_download = base64.b64encode(csv_path.read_bytes()).decode("ascii")
    horizons = sorted({run.horizon for run in report.runs})
    horizon = str(horizons[0]) if len(horizons) == 1 else f"{horizons[0]}–{horizons[-1]}"
    counts = (
        ("Episodes", len(report.runs)), ("Scenarios", len({run.scenario_id for run in report.runs})),
        ("Strategies", len({run.strategy_id for run in report.runs})), ("Turns per run", horizon),
    )
    counter_cards = "".join(f"<div><strong>{value}</strong><span>{label}</span></div>" for label, value in counts)
    details = _table(("Scenario", "Strategy", "Split", "Metric", "Material", "n", "Mean", "Sample SD"), (
        (row.scenario, row.strategy, row.split, _label(row.metric), row.material or "—", row.n,
         _number(row.mean, row.metric), _number(row.sample_stddev, row.metric))
        for row in report.summaries
    ))
    model = ""
    if any(row.metric in _MODEL for row in report.summaries):
        model = f"<section><h2>Model telemetry</h2>{_comparison(report, _MODEL)}</section>"
    path.write_text(f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Experiment evaluation</title><style>{_STYLE}</style></head>
<body>
<header><div><h1>Experiment evaluation</h1><p>Compare policies across completed simulation episodes.</p></div>
<a class="download" href="data:text/csv;base64,{csv_download}" download="comparison.csv">Download CSV</a></header>
<nav aria-label="Report sections"><a href="#overview">Overview</a><a href="#curves">Turn charts</a>
<a href="#examples">Examples</a><a href="#metrics">All metrics</a></nav>
<main>
<section id="overview"><h2>Overview</h2><div class="counts">{counter_cards}</div>
{_comparison(report, _OVERVIEW)}</section>
{model}
<section id="curves"><h2>Turn charts</h2>
<p>Each line shows the episode closest to the median reward for its strategy and scenario.
Hover or focus a chart and use the arrow keys to inspect turns.</p>{charts}</section>
<section id="examples"><h2>Trades and rejections</h2>
<p>Examples show the largest single-material trade volume and the most rejected actions in one turn for each strategy and scenario.</p>
{_examples(report)}</section>
<section id="metrics"><h2>All metrics</h2>
<p>Each episode contributes one value. The sample standard deviation describes the spread across recorded runs.
Missing measurements are shown as a dash.</p>{details}</section>
</main>
<script type="application/json" id="chart-data">{data}</script><script>{_CHARTS}</script>
</body></html>
""", encoding="utf-8")


_STYLE = """
* { box-sizing: border-box; }
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #17233c; background: #f0f3f8; }
body { max-width: 1220px; padding: 2rem clamp(1rem, 3vw, 2.5rem); margin: auto; }
header, nav, section { background: white; border: 1px solid #dce3ee; border-radius: 14px; padding: 1.25rem; }
header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem; }
h1, h2, h3, p, ul { margin: 0 0 .65rem; }
h1 { font-size: clamp(1.7rem, 5vw, 2.65rem); letter-spacing: -.05em; }
h2 { font-size: 1.45rem; letter-spacing: -.025em; }
h3, figcaption { font-size: 1rem; font-weight: 650; }
p, .muted, small, output { color: #4a5870; }
header p, article p { margin-bottom: .3rem; }
nav { display: flex; flex-wrap: wrap; gap: 1rem; margin-block: .8rem 1rem; padding-block: .65rem; }
a { color: #2456a3; text-underline-offset: .2em; }
.download { padding: .55rem .85rem; border-radius: 8px; background: #1d3863; color: white; }
main { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; }
.counts, .chart-grid, .examples { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr)); gap: .75rem; }
.counts { margin-block: .8rem 1rem; }
.counts div, figure, article { background: #f7f9fc; border: 1px solid #e1e7f0; border-radius: 10px; padding: .75rem; }
.counts strong { display: block; font-size: 1.45rem; font-variant-numeric: tabular-nums; }
.counts span, .legend, small, output, th, td { font-size: .85rem; }
.table-scroll { overflow: auto; border: 1px solid #e1e7f0; border-radius: 8px; }
table { width: 100%; border-collapse: collapse; text-align: left; font-variant-numeric: tabular-nums; }
td, th { padding: .6rem .7rem; border-bottom: 1px solid #e1e7f0; white-space: nowrap; }
th { background: #f0f4fa; }
tr:last-child td { border-bottom: 0; }
.chart-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 25rem), 1fr)); margin-block: .65rem 1.2rem; }
figure { margin: 0; }
canvas { width: 100%; height: 190px; display: block; }
.legend { display: flex; flex-wrap: wrap; gap: .75rem; color: #3a4960; }
.legend i { width: .65rem; height: .65rem; border-radius: 2px; display: inline-block; margin-right: .25rem; }
li { margin-block: .25rem; }
code { overflow-wrap: anywhere; }
"""

_CHARTS = """
const charts = JSON.parse(document.getElementById("chart-data").textContent);
for (const [id, chart] of Object.entries(charts)) {
  const canvas = document.getElementById(id);
  const output = canvas.nextElementSibling;
  const context = canvas.getContext("2d");
  let firstTurn = Infinity, lastTurn = -Infinity, low = Infinity, high = -Infinity;
  let focusedTurn = null;
  for (const {points} of chart.series) {
    for (const [turn, value] of points) {
      firstTurn = Math.min(firstTurn, turn);
      lastTurn = Math.max(lastTurn, turn);
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
  }
  if (["reward", "fulfillment", "fixed_basket_fulfillment"].includes(chart.metric)) {
    low = Math.min(0, low);
    high = Math.max(1, high);
  } else if (chart.metric !== "closing_population") {
    low = Math.min(0, low);
  }
  if (high === low) {
    high += 1;
    if (chart.metric === "closing_population") low -= 1;
  }
  const left = 51, top = 12, right = 12, bottom = 25;
  const print = (value) => Number(value.toPrecision(4)).toLocaleString();
  function draw() {
    const {width, height} = canvas.getBoundingClientRect();
    const dpr = devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    context.scale(dpr, dpr);
    const innerWidth = width - left - right, innerHeight = height - top - bottom;
    const x = (turn) => left + (turn - firstTurn) * innerWidth / Math.max(1, lastTurn - firstTurn);
    const y = (value) => top + (high - value) * innerHeight / (high - low);
    context.font = "11px system-ui";
    context.fillStyle = "#47556d";
    context.strokeStyle = "#d6deea";
    context.textAlign = "right";
    for (let index = 0; index <= 4; index++) {
      const ordinate = top + index * innerHeight / 4;
      context.beginPath();
      context.moveTo(left, ordinate);
      context.lineTo(width - right, ordinate);
      context.stroke();
      context.fillText(print(high - index * (high - low) / 4), left - 6, ordinate + 4);
    }
    context.textAlign = "left";
    context.fillText(firstTurn, left, height - 7);
    context.textAlign = "center";
    context.fillText("Turn", left + innerWidth / 2, height - 7);
    context.textAlign = "right";
    if (lastTurn !== firstTurn) context.fillText(lastTurn, width - right, height - 7);
    for (const {color, points} of chart.series) {
      context.strokeStyle = color;
      context.fillStyle = color;
      context.lineWidth = 2;
      context.beginPath();
      points.forEach(([turn, value], index) => {
        if (index === 0) context.moveTo(x(turn), y(value));
        else context.lineTo(x(turn), y(value));
      });
      context.stroke();
      if (points.length === 1) {
        const [turn, value] = points[0];
        context.beginPath();
        context.arc(x(turn), y(value), 3, 0, 2 * Math.PI);
        context.fill();
      }
    }
    if (focusedTurn === null) return;
    context.strokeStyle = "#66748e";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(x(focusedTurn), top);
    context.lineTo(x(focusedTurn), height - bottom);
    context.stroke();
    const values = chart.series.map(({name, points}) => {
      const point = points.find(([turn]) => turn === focusedTurn);
      return point ? name + " " + print(point[1]) : null;
    }).filter(Boolean);
    output.textContent = ["Turn " + focusedTurn, ...values].join(" · ");
  }
  function focusTurn(value) {
    const turn = Math.max(firstTurn, Math.min(lastTurn, value));
    if (turn !== focusedTurn) {
      focusedTurn = turn;
      draw();
    }
  }
  canvas.addEventListener("pointermove", (event) => {
    const rectangle = canvas.getBoundingClientRect();
    const fraction = (event.clientX - rectangle.left - left) / (rectangle.width - left - right);
    focusTurn(Math.round(firstTurn + fraction * (lastTurn - firstTurn)));
  });
  canvas.addEventListener("pointerleave", () => { focusedTurn = null; draw(); });
  canvas.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    focusTurn((focusedTurn ?? firstTurn) + (event.key === "ArrowRight" ? 1 : -1));
  });
  new ResizeObserver(draw).observe(canvas);
  draw();
}
"""
