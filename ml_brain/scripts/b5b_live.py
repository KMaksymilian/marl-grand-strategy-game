"""Short live scaling checks, with exactly one learning settlement."""
import argparse
from dataclasses import replace
import json
from pathlib import Path

from . import batch
from .b5b_matrix import execute
from .b5b_scale import site
from ..policies.space import PolicySpace


def run(root):
    root.mkdir(exist_ok=True, parents=True)
    records = []
    base = batch.Plan(profile="partitioned", backend="cuda", episodes=2, turns=5,
                      eval_every=2, checkpoint_every=2, validation=1)
    for scenario in ("reference-trade", "b5b-five", "continental-training"):
        plan = replace(base, scenario=f"scenarios/{scenario}.toml", name=scenario)
        with batch.environment(plan) as env:
            turn = env.reset(batch.derive(plan.seed, "train", 1))
            head = site(turn, plan.actor, plan.bins)
            reduced = site(turn, plan.actor, plan.bins, PolicySpace())
        execute(root, plan, keep=True)
        run_path = root / scenario
        rows = [r for r in map(json.loads, (run_path/"episodes.jsonl").read_text().splitlines())
                if r["mode"] == "train"]
        if len(rows) != plan.episodes or any(r["counts"]["fallbacks"] for r in rows):
            raise RuntimeError("incomplete live training")
        records.append(dict(scenario=scenario, settlements=len(turn.settlement_observations),
                            nations=len(turn.nation_observations), learners=1,
                            raw=head.raw_count, scored=len(head.head.valid_indices),
                            top8=len(reduced.head.valid_indices), updates=rows[-1]["final"]["updates"],
                            turns=sum(r["turns"] for r in rows), seconds=sum(r["elapsed_s"] for r in rows),
                            peak_vram=max(r["peak_vram"] for r in rows)))
    (root/"live.json").write_text(json.dumps(records, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
