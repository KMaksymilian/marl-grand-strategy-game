"""Run one stage of B.5B. Example: python -m ml_brain.scripts.b5b_matrix target/b5b B"""
import argparse
from dataclasses import asdict
from itertools import product
import json
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory
from time import perf_counter
import traceback

from . import batch

PROFILES = ("compact", "enriched", "contextual", "relative", "partitioned")
VIGILANCE = (999, 990, 975, 950, 900, 850)
BUDGET = {"A": (2, 3), "B": (10, 25), "C": (10, 25), "D": (50, 25), "E": (10, 100)}


def finalist(value):
    name, _, rho = value.partition(":")
    if name not in PROFILES or int(rho or 999) not in VIGILANCE:
        raise argparse.ArgumentTypeError("expected profile:975 or another sweep value")
    return name, int(rho or 999)


def plans(args):
    stage = args.stage
    episodes, turns = BUDGET[stage]
    if stage in ("D", "E"):
        if not args.finalists:
            raise ValueError("specify --finalists profile:975 after reviewing the screening results")
        variants = [("compact", 999), *args.finalists]
    else:
        profiles = args.profiles or (("partitioned",) if stage == "C" else PROFILES)
        variants = product(profiles, VIGILANCE if stage == "C" else (999,))
    seeds = args.seeds or ((42,) if stage == "A" else (42, 43, 44))
    devices = ("python", "cpu", "cuda") if stage == "A" else ("cuda",)
    for (profile, rho), seed, backend in product(dict.fromkeys(variants), seeds, devices):
        name = f"{profile}-v{rho}-s{seed}-{backend}"
        yield batch.Plan(name=name, seed=seed, validation_seed=42, backend=backend,
                         episodes=episodes, turns=turns, profile=profile,
                         state_vigilance=rho / 1000, action_vigilance=.999,
                         validation=1 if stage == "A" else 3, trace=stage == "A",
                         checkpoint_every=min(episodes, 10), eval_every=min(episodes, 10))


def execute(folder, plan, keep):
    root = folder / plan.name
    config = asdict(plan)
    fresh = not root.exists()
    if not fresh:
        if json.loads((root / "config.json").read_text()) != config:
            raise ValueError(f"plan changed: {root}")
        if int((root / "latest").read_text()) == plan.episodes:
            print("complete", root, flush=True)
            return
    if disk_usage(folder).free < 2 * 1024**3:
        raise RuntimeError("less than 2 GiB free")
    if plan.backend == "cuda":
        import torch
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    print("train" if fresh else "resume", root, flush=True)
    start = perf_counter()
    if fresh:
        with TemporaryDirectory(dir=folder) as temp:
            path = Path(temp) / "plan.json"
            path.write_text(json.dumps(config))
            batch.run("train", root, config=path)
    else:
        batch.run("resume", root)
    elapsed = perf_counter() - start
    latest = int((root / "latest").read_text())
    if latest != plan.episodes:
        raise RuntimeError(f"incomplete experiment: {root}")
    final = root / f"cp-{latest}"
    manifest = json.loads((final / "manifest.json").read_text())
    if batch.metrics_digest(root / "episodes.jsonl", manifest["metrics_offset"]) != manifest["metrics_hash"]:
        raise ValueError("uncommitted episode metrics")
    sizes = {p.parent.name: p.stat().st_size for p in root.glob("cp-*/model.json")}
    (root / "cost.json").write_text(json.dumps(dict(seconds=elapsed, resumed=not fresh,
                                                    checkpoint_bytes=sizes), indent=2))
    if fresh and not keep:
        # Never prune a pre-existing series, initial state, final weights or manifests.
        for n in range(plan.checkpoint_every, latest, plan.checkpoint_every):
            archive = root / f"cp-{n}"
            # Keep metadata outside cp-* directories so batch.replay picks a real model.
            (archive / "manifest.json").rename(root / f"manifest-{n}.json")
            (archive / "model.json").unlink()
            archive.rmdir()
    print("elapsed", round(elapsed, 2), root, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=list("ABCDEF"))
    parser.add_argument("--profiles", choices=PROFILES, nargs="+")
    parser.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--finalists", type=finalist, nargs="+")
    parser.add_argument("--keep-checkpoints", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    folder = args.root / args.stage
    if not args.dry_run:
        folder.mkdir(parents=True, exist_ok=True)
    if args.stage == "F":
        if not args.dry_run:
            from .b5b_scale import measure
            measure(folder, (args.profiles or ["partitioned"])[0])
        return
    for plan in plans(args):
        if args.dry_run:
            print(json.dumps(asdict(plan)))
            continue
        try:
            execute(folder, plan, args.keep_checkpoints)
        except (Exception, KeyboardInterrupt):
            with (folder / "failures.log").open("a", encoding="utf-8") as failures:
                print(plan.name, file=failures)
                traceback.print_exc(file=failures)
            raise


if __name__ == "__main__":
    main()
