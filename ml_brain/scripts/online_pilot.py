"""Reproduce the paired online pilot, checkpoint checks and growth curve."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

from .td_falcon_online import arguments, run

ROOT = Path("target/pilot")


def trial(name, *options):
    row = run(arguments(["--diagnostics", "trace", "--output", str(ROOT / name), *map(str, options)]))
    f = row["final"]
    print(name, row["turns"], f["categories"], f["updates"], row["counts"].get("hit", 0),
          row["bytes"], round(row["stats"]["select_ns"]["median"]/1e6, 3),
          round(row["stats"]["turn_ns"]["mean"]/1e6, 2), flush=True)
    return row


def checks():
    train, repeat, frozen = (ROOT / f"{name}.json" for name in ("train", "repeat", "frozen"))
    first = trial("train", "--save", train)
    second = trial("repeat", "--save", repeat)
    if first["digest"] != second["digest"] or train.read_bytes() != repeat.read_bytes():
        raise AssertionError("non-repeatable training")
    evaluation = trial("eval", "--mode", "eval", "--load", train, "--save", frozen)
    a, b = [json.loads(p.read_text()) for p in (train, frozen)]
    for key in ("mode", "digest"):
        del a[key], b[key]
    if a != b or evaluation["counts"].get("update", 0):
        raise AssertionError("evaluation mutated the checkpoint")
    trial("step", "--credit-assignment", "one_step_td")


def curves():
    rows = [json.loads(line) for line in (ROOT / "growth/events.jsonl").read_text().splitlines()]
    turns = [r for r in rows if r["event"] == "turn"]
    actors = [r for r in rows if r["event"] == "actor_turn"]
    decisions = [r for r in rows if r["event"] == "decision"]
    timings = [ns for turn in turns for ns in turn.get("selections_ns", ())]
    if timings:
        for decision, timing in zip(decisions, timings, strict=True):
            decision["select_ns"] = timing
    for n in (10, 25, 50, 100):
        window = [r["select_ns"] for r in decisions if n-5 <= r["turn"] < n]
        if len(turns) >= n and window:
            print(n, turns[n-1], median(window)/1e6, sum(r["reward"] for r in actors[:n]))
    panels = [
        ("Kategorie", [(r["turn"], r["categories"]) for r in turns]),
        ("Pamięć [MB]", [(r["turn"], r["bytes"]/1e6) for r in turns]),
        ("Udział ponownych aktualizacji", [(r["turn"], 1-r["categories"]/max(1,r["updates"])) for r in turns]),
        ("Nagroda", [(r["turn"], r["reward"]) for r in actors]),
        ("Wybór [ms] / liczba kategorii", [(r["categories"], r["select_ns"]/1e6) for r in decisions]),
    ]
    final_q = {r["category"]: r["q_after"] for r in rows if r["event"] == "update"}
    histogram = Counter(round(q * 1e6) for q in final_q.values())
    panels.append(("Liczba kategorii / Q (milionowe)", sorted(histogram.items())))
    paired = [json.loads(p.read_text()) for p in ROOT.glob("v*/summary.json")]
    if paired:
        panels.append(("Kategorie / vigilance", [(r["config"]["state_vigilance"],
                                                  r["final"]["categories"]) for r in paired]))
    grid = Path("target/art_grid.json")
    if grid.exists():
        data = [r for r in json.loads(grid.read_text())
                if r["role"] == "settlement" and r["categories"] == 500]
        for field in ("before", "after"):
            panels.append((f"ART {field} [ms] / kandydaci",
                           [(r["candidates"], r[field][0]/1000) for r in data]))
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{len(panels)*205+20}" font-family="sans-serif">',
           '<rect width="100%" height="100%" fill="white"/>']
    for i, (name, points) in enumerate(panels):
        top = 40 + i*205
        xmin = min(x for x, y in points)
        xmax = max(x for x, y in points)
        lo, hi = min(y for x, y in points), max(y for x, y in points)
        svg.append(f'<text x="95" y="{top-15}">{name} · X 0–{xmax}</text>')
        for y in (lo, hi):
            height = top + 140*(hi-y)/(hi-lo or 1)
            svg.append(f'<text x="5" y="{height}">{y:.3g}</text>'
                       f'<path d="M95 {height}h630" stroke="#ddd"/>')
        for x, y in points:
            svg.append(f'<circle cx="{95+630*(x-xmin)/(xmax-xmin or 1)}" cy="{top+140*(hi-y)/(hi-lo or 1)}" '
                       'r="2" fill="#146797"/>')
    (ROOT / "growth.svg").write_text("".join(svg)+"</svg>", encoding="utf8")


if __name__ == "__main__":
    checks()
    for vigilance in (.9, .95, .99, .999):
        for seed in (7, 8, 9):
            trial(f"v{vigilance}-{seed}", "--state-vigilance", vigilance,
                  "--seed", seed, "--policy-seed", seed, "--turns", 25)
    trial("growth", "--turns", 100)
    curves()
