"""Verify the frozen benchmark contract and export accounting for 2, 5 and 20 learners."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

from ml_brain.scripts.flat_marl_eval import PROTOCOL, read


def digest(path):
    with path.open("rb") as stream:
        return sha256(stream.read()).hexdigest()


def verify_training(root, runs, selection):
    table, actors = [], []
    for path in runs:
        config = read(path / "config.json")
        for entry in sorted(path.glob("cp-*/metrics.json")):
            d = read(entry)
            model = d["model"]
            values = d["per_actor"]
            n = len(config["ids"])
            if set(map(int, values)) != set(config["ids"]) or min(v["updates"] for v in values.values()) <= 0:
                raise ValueError(f"{path}: missing learner updates")
            if d["reason"] != "terminated" or d["turns"] != 100 or d["closure_turns"] != 0:
                raise ValueError(f"{path}: incomplete joint episode")
            if digest(entry.parent / "model.json") != d["checkpoint_hash"]:
                raise ValueError(f"{path}: weights changed")
            if digest(entry.parent / "trace.jsonl") != d["trace_hash"]:
                # Training hashes logical LF-delimited records on Windows.
                with (entry.parent/"trace.jsonl").open(encoding="utf8") as stream:
                    normalized = sha256()
                    for line in stream:
                        normalized.update(line.encode())
                if normalized.hexdigest() != d["trace_hash"]:
                    raise ValueError(f"{path}: training trace changed")
            for i, row in values.items():
                actors.append(dict(learners=n, episode=d["episode"], actor=int(i), **row))
            table.append(dict(learners=n, episode=d["episode"], world_turns=d["turns"],
                              decisions=sum(r["decisions"] for r in values.values()),
                              voluntary=sum(r["draws"] for r in values.values()),
                              updates=sum(r["updates"] for r in values.values()), seconds=d["elapsed_s"],
                              rust_s=d["rust_s"], learn_s=d["learn_s"], ram=d["process_peak_bytes"],
                              vram_allocated=d["peak_allocated"], vram_reserved=d["peak_reserved"],
                              categories=model["categories"], replacements=model["replacements"],
                              capacity_rejections=model["capacity_rejections"],
                              checkpoint_bytes=d["checkpoint_bytes"], checkpoint_hash=d["checkpoint_hash"]))
    if [(r["learners"], r["episode"]) for r in table] != [(2, 1), (5, 1), (20, 1), (20, 2)]:
        raise ValueError("unexpected training budget")
    if selection["winner"]["sha256"] not in [r["checkpoint_hash"] for r in table if r["learners"] == 20]:
        raise ValueError("selected checkpoint is outside training budget")
    keys = sorted({key for row in actors for key in row})
    with (root / "training-actors.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, keys)
        writer.writeheader()
        writer.writerows(actors)
    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("runs", type=Path, nargs=3)
    args = parser.parse_args()
    protocol = read(PROTOCOL)
    selection = read(args.root/"selection.json")
    rows = read(args.root / "paired-results.json")
    required = {(v, arm) for v in protocol["test"] for arm in protocol["test_arms"]}
    if {(r["variant"], r["arm"]) for r in rows} != required or len(rows) != len(required):
        raise ValueError("incomplete test suite")
    for group in rows:
        folder = args.root / "test" / group["variant"]
        arm = group["arm"]
        data = read(folder / f"{arm}.json")
        if data["trace_sha256"] != digest(folder / f"{arm}.jsonl"):
            raise ValueError("test trace changed")
        settlements = group["settlements"]
        if sorted(s["id"] for s in settlements) != list(range(20)):
            raise ValueError("incomplete settlement roster")
        for s in settlements:
            periods = s["periods"]
            if any(p["owner"] is None for p in periods) or sum(
                    p["last_turn"]-p["first_turn"]+1 for p in periods) != 100:
                raise ValueError("missing controller observations")
    table = verify_training(args.root, args.runs, selection)
    output = dict(training=table, matched_world_turns=200,
                  matched_voluntary_choices=sum(r["voluntary"] for r in table if r["learners"]==20),
                  test_episodes=len(rows), physical_settlement_comparisons=20*len(rows))
    (args.root/"budget.json").write_text(json.dumps(output,indent=2),encoding="utf8")


if __name__ == "__main__":
    main()
