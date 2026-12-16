"""Opt-in real-bridge reproducibility checks. No external service or benchmark."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from ..episodes.training import Settings, episode, load, train_run


def verify(binary, root):
    solo = Settings()
    continuous = root / "continuous"
    split = root / "split"
    train_run(binary, continuous, solo, 2)
    train_run(binary, split, solo, 1, workers=3)
    train_run(binary, split, solo, 1, resume=split / "checkpoint-1.json")
    for step in (1, 2):
        name = f"checkpoint-{step}.json"
        if (continuous / name).read_bytes() != (split / name).read_bytes():
            raise AssertionError(f"checkpoint {step} differs")
    settings = Settings(self_play=True)
    stats = train_run(binary, root, settings, 1)
    if stats["steps"] != [100] * 5:
        raise AssertionError("unexpected self-play transition counts")
    _, models, _ = load(root / "checkpoint-1.json", binary)
    before = [m.dump() for m in models]
    for seats in ({}, dict(enumerate(models))):
        result = episode(binary, 2114, 2026, 99, settings, seats)
        if (result["turns"], result["transitions"]) != (100, 500):
            raise AssertionError("unexpected reference run length")
    if before != [m.dump() for m in models]:
        raise AssertionError("evaluation mutated self-play models")
    print("Verified resume, actor parallelism, Random and frozen self-play.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        verify(args.bridge, Path(directory))
