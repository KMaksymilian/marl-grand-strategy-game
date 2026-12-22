"""Render raw episode curves from one or more run directories without dependencies."""
import argparse
from collections import defaultdict
from html import escape
import json
from pathlib import Path
from statistics import mean

PANELS = (
    ("TRAIN welfare", "episode", "welfare_end"),
    ("TRAIN discounted return", "episode", "discounted_return"),
    ("EVAL mean welfare", "episode", "welfare_end"),
    ("ART categories", "episode", "final.categories"),
    ("ART categories", "final.updates", "final.categories"),
    ("Reuse fraction", "episode", "reuse"),
    ("Category memory (bytes)", "episode", "bytes"),
    ("Mean selection (ns)", "final.categories", "stats.select_ns.mean"),
    ("Epsilon", "final.choices", "final.epsilon"),
    ("No commands (fraction)", "episode", "empty_share"),
    ("Mean absolute TD error", "episode", "stats.abs_td.mean"),
    ("Final TRAIN Q histogram (count)", "bin centre", "q_histogram"),
)


def field(row, path):
    for k in path.split("."):
        row = (row or {}).get(k)
    return row


def points(rows, panel):
    title, x, y = panel
    if title.startswith("EVAL"):
        groups = defaultdict(list)
        for row in rows:
            if row["mode"] == "eval" and row[y] is not None:
                groups[row[x]].append(row[y])
        return [(k, mean(v)) for k, v in sorted(groups.items())]
    training = [row for row in rows if row["mode"] == "train"]
    if y == "q_histogram":
        if not training:
            return []
        return [((i+.5)/20, n) for i, n in enumerate(training[-1][y])]
    return [(field(r, x), field(r, y)) for r in training if field(r, y) is not None]


def chart(panel, series):
    title, axis, _ = panel
    out = [f'<section><h2>{title}</h2><svg viewBox="0 0 540 275">']
    if axis == "episode" and len(series) > 1:
        groups = defaultdict(list)
        for run in series:
            for x, y in run:
                groups[x].append(y)
        series = series + [[(x, mean(v)) for x, v in sorted(groups.items()) if len(v) == len(series)]]
    all_points = [p for run in series for p in run]
    if not all_points:
        return f'<section><h2>{title}</h2>No measurements</section>'
    xs, ys = zip(*all_points)
    left, right = min(xs), max(xs)
    low, high = min(ys), max(ys)
    out.append('<path d="M92 20 V230 H510" fill="none" stroke="#90a0af"/>')
    for tick in range(5):
        t = tick/4
        out.append(f'<text x="86" y="{234-210*t}" text-anchor="end">{low+t*(high-low):.4g}</text>')
        out.append(f'<text x="{92+418*t}" y="248" text-anchor="middle">{left+t*(right-left):.4g}</text>')
    for i, run in enumerate(series):
        color = f'hsl({(210+137*i)%360},70%,39%)'
        path = []
        for x, y in run:
            px = 92+418*(x-left)/(right-left or 1)
            py = 230-210*(y-low)/(high-low or 1)
            path.append(f'{px},{py}')
            out.append(f'<circle cx="{px}" cy="{py}" r="3" fill="{color}"><title>#{i+1} {x}, {y}</title></circle>')
        out.append(f'<polyline points="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="1.6"/>')
    return ''.join(out) + f'<text x="300" y="270" text-anchor="middle">{axis}</text></svg></section>'


def render(paths):
    data = []
    output = ['<!doctype html><meta charset="utf-8"><title>Sequential TD-FALCON</title>',
              '<style>body{font:14px system-ui;color:#192e42;margin:3%}main{display:grid;'
              'grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:20px}'
              'section{padding:1em;background:#f4f7fa}h2{font-size:17px}svg{width:100%}</style>',
              '<h1>Sequential TD-FALCON</h1>']
    labels = [str(p) for p in paths]
    if len(paths) > 1:
        labels.append("Mean across runs (shared episodes only)")
    for i, label in enumerate(labels):
        output.append(f'<b style="color:hsl({(210+137*i)%360},70%,39%)">#{i+1} {escape(label)}</b> &nbsp; ')
    for directory in paths:
        with (directory / "episodes.jsonl").open(encoding="utf8") as stream:
            data.append([json.loads(line) for line in stream])
    for i, rows in enumerate(data, 1):
        for mode in ("train", "eval"):
            group = [r for r in rows if r["mode"] == mode and "elapsed_s" in r]
            elapsed = sum(r["elapsed_s"] for r in group)
            if elapsed:
                decisions = sum(r["counts"]["voluntary"] for r in group)
                updates = sum(r["changes"]["updates"] for r in group)
                output.append(f"<p>#{i} {mode.upper()} | {elapsed:.3f} s | "
                              f"{decisions/elapsed:.2f} decisions/s | {updates/elapsed:.2f} updates/s</p>")
    output.append("<main>")
    for panel in PANELS:
        output.append(chart(panel, [points(rows, panel) for rows in data]))
    (paths[0] / "curves.html").write_text("\n".join(output)+"</main>", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    render(parser.parse_args().runs)
