"""Run a paired pilot across state vigilance levels and independent training seeds."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

from ml_brain.training.batch import Plan, run
from .batch_report import render


SEEDS = (42, 43, 44)
LEVELS = (.999, .99, .95)


def sweep(root, episodes, turns):
    if episodes <= 0 or episodes % 5:
        raise ValueError("episodes must be a positive multiple of five")
    root.mkdir(parents=True)
    for seed in SEEDS:
        for vigilance in LEVELS:
            label = f"{seed}-{vigilance}"
            plan = Plan(seed=seed, state_vigilance=vigilance, episodes=episodes,
                        turns=turns, eval_every=5, validation=3, checkpoint_every=5)
            config = root / f"{label}.json"
            config.write_text(json.dumps(asdict(plan)), encoding="utf8")
            start = perf_counter()
            run("train", root / label, config=config)
            (root / label / "seconds.txt").write_text(str(perf_counter() - start))


def measurements(folder):
    with (folder / "episodes.jsonl").open(encoding="utf8") as stream:
        rows = [json.loads(line) for line in stream]
    train = [r for r in rows if r["mode"] == "train"]
    evaluation = [r for r in rows if r["mode"] == "eval"]
    last = train[-1]
    selections = [r["stats"]["select_ns"] for r in train if r["counts"].get("decision")]
    choices = sum(s["n"] for s in selections)
    updates = last["final"]["updates"]
    empty = sum(r["counts"]["empty"] for r in train)
    turns = sum(r["counts"]["actor_turn"] for r in train)
    return (
        mean(r["welfare_end"] for r in evaluation if r["episode"] == 0),
        mean(r["welfare_end"] for r in evaluation if r["episode"] == last["episode"]),
        last["final"]["categories"], updates,
        100 * sum(r["reused"] for r in train) / max(1, updates),
        last["bytes"] / 2**20,
        sum(s["mean"] * s["n"] for s in selections) / max(1, choices) / 1e6,
        100 * empty / turns,
        sum(r["elapsed_s"] for r in train),
        sum(r["elapsed_s"] for r in evaluation),
        float((folder / "seconds.txt").read_text()),
    )


def report(root):
    lines = ["| ρ stanu | seed | EVAL 0 | EVAL koniec | ART | aktualizacje | ponowne % | MiB | wybór ms | puste % | TRAIN s | EVAL s | razem s |",
             "|" + "---|" * 13]
    expected = {}
    for vigilance in LEVELS:
        paths = [root / f"{seed}-{vigilance}" for seed in SEEDS]
        for seed, path in zip(SEEDS, paths):
            with (path / "episodes.jsonl").open(encoding="utf8") as stream:
                schedule = [(r["mode"], r["episode"], r["seed"], r["policy_seed"], r["turns"])
                            for r in map(json.loads, stream)]
            if schedule != expected.setdefault(seed, schedule):
                raise ValueError(f"unpaired seeds or turn budgets for {path}")
        render(paths)
        values = [measurements(path) for path in paths]
        values.append([mean(col) for col in zip(*values)])
        for seed, row in zip((*SEEDS, "średnia"), values):
            cells = [f"{value:.{6 if i < 2 else 2}f}" for i, value in enumerate(row)]
            lines.append(f"| {vigilance} | {seed} | " + " | ".join(cells) + " |")
    (root / "results.md").write_text("\n".join(lines)+"\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--episodes", type=int, default=5)
    parser.add_argument("--turns", type=int, default=8)
    args = parser.parse_args()
    sweep(**vars(args))
    report(args.root)
