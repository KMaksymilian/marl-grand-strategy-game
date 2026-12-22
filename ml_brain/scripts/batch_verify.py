"""Compare complete Rust-backed training traces across process and EVAL boundaries."""
import argparse
from hashlib import sha256
from itertools import zip_longest
import json
from pathlib import Path
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def events(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            yield {k: v for k, v in json.loads(line).items() if k != "bytes" and not k.endswith("_ns")}


def training(directory, episodes, validation):
    rows = (directory / "episodes.jsonl").read_text(encoding="utf8").splitlines()
    train, frozen = [], []
    for row in map(json.loads, rows):
        (train if row["mode"] == "train" else frozen).append(row)
    require([r["episode"] for r in train] == list(range(1, episodes + 1)), directory)
    require(len(frozen) == 3 * validation, directory)
    if frozen:
        require([r["episode"] for r in frozen] == [0, episodes // 2, episodes], "EVAL schedule")
        require(len({r["seed"] for r in frozen}) == 1, "EVAL seed changed")
        require(not {r["seed"] for r in train}.intersection(r["seed"] for r in frozen), "seed overlap")
    for row in frozen:
        require(row["mode"] == "eval" and row["initial"] == row["final"], "EVAL mutation")
    for previous, current in zip(train, train[1:]):
        require(previous["final"] == current["initial"], "model reset")
    require(train[-1]["final"]["updates"] > 0, "no training")
    return train


def logical_state(folder):
    state = json.loads((folder / "manifest.json").read_text())
    for key in ("metrics_offset", "metrics_hash", "digest"):
        del state[key]  # metrics include wall-clock durations
    return state


def compare(reference, candidate, episodes, validation):
    baseline = training(reference, episodes, 1)
    actual = training(candidate, episodes, validation)
    fields = ("seed", "policy_seed", "initial", "final", "digest", "total_reward", "discounted_return")
    for i, (a, b) in enumerate(zip(baseline, actual), 1):
        for key in fields:
            require(a[key] == b[key], f"{candidate}, episode {i}, {key}")
        name = f"train-{i}.jsonl"
        seen = set()
        for line, (x, y) in enumerate(zip_longest(events(reference / name), events(candidate / name)), 1):
            require(x == y, f"{candidate}, {name}, line {line}")
            if x["event"] == "decision" and "decision" not in seen:
                require(x["decision"] == 0, f"history not empty in {name}")
            seen.add(x["event"])
        require({"actor_turn", "decision", "update"} <= seen, f"incomplete trace {name}")
    checkpoint = Path(f"cp-{episodes}")
    left, right = logical_state(reference / checkpoint), logical_state(candidate / checkpoint)
    if not validation:
        left["plan"]["eval_every"] = 0
    require(left == right, f"{candidate}, logical experiment state")
    data = (reference / checkpoint / "model.json").read_bytes()
    actual_data = (candidate / checkpoint / "model.json").read_bytes()
    require(json.loads(data) == json.loads(actual_data),
            f"{candidate}, model including RNG")
    return sha256(actual_data).hexdigest()


def verify(root, episodes=20, turns=3, backend="python"):
    if episodes < 2 or episodes % 2:
        raise ValueError("expected an even episode count >= 2")
    root.mkdir(parents=True, exist_ok=False)
    half = episodes // 2
    cli = [sys.executable, "-m", "ml_brain.scripts.batch"]
    full, split, isolated = (root / name for name in ("full", "split", "no-eval"))
    for directory in (full, split, isolated):
        config = dict(episodes=episodes, turns=turns, eval_every=0 if directory == isolated else half,
                      validation=1, checkpoint_every=half, trace=True, seed=42, backend=backend)
        path = directory.with_suffix(".json")
        path.write_text(json.dumps(config), encoding="utf8")
        stop = ["--until", str(half)] if directory == split else []
        subprocess.run([*cli, "train", directory, "--config", path, *stop], check=True)
        if directory == split:
            subprocess.run([*cli, "resume", directory], check=True)
    result = dict(episodes=episodes, turns=turns, resume=compare(full, split, episodes, 1),
                  eval_isolation=compare(full, isolated, episodes, 0))
    (root / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--episodes", type=int, default=20)
    parser.add_argument("--backend", choices=("python", "cpu", "cuda", "auto"), default="python")
    parser.add_argument("--turns", type=int, default=3)
    print(json.dumps(verify(**vars(parser.parse_args()))))
