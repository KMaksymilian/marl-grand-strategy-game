"""Run paired TD-FALCON checkpoint selection and held-out comparisons."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path
from statistics import fmean

from . import training as tr
from .marl import bridge, map_hash, seed_for
from .td_metrics import SUCCESS, paired_bootstrap

_TRAIN = (2114, 2115, 2118)  # includes the reward calibration pool
_POLICIES = ("random", "reference", "before", "trained", "cross", "against_reference")
_MEASURES = ("success", "survived", "mean_g", "mean_n", "final_p", "critical_deficit_rate")


def _maps(binary, validation, test):
    seeds = [*_TRAIN, *validation, *test]
    if len(set(seeds)) != len(seeds):
        raise ValueError("duplicate or overlapping map seeds")
    hashes = {}
    for seed in seeds:
        with bridge(binary, seed) as engine:
            digest = map_hash(engine.reset(2026))
        if digest in hashes.values():
            raise ValueError(f"duplicate map geometry for seed {seed}")
        hashes[seed] = digest
    return hashes


def _fit(job):
    binary, folder, seed, mode, episodes = job
    tr.train_run(binary, folder, tr.Settings(seed=seed, mode=mode), episodes)


def _play(job):
    binary, split, seed, mode, terrain, digest, seat, policy, checkpoint, rival = job
    settings = tr.Settings(seed=seed, mode=mode)
    players = {}
    if policy == "before":
        players[seat] = tr.initial(settings)[0]
    elif checkpoint:
        players[seat] = tr.load(checkpoint, binary)[1][0]
    if rival:
        players[(seat + 1) % 5] = tr.load(rival, binary)[1][0]
    snapshots = [p.dump() for p in players.values()]
    references = (seat,) if policy == "reference" else ()
    if policy == "against_reference":
        references = tuple(i for i in range(5) if i != seat)
    result = tr.episode(
        binary, terrain, seed_for(seed, split, "world", terrain),
        seed_for(seed, split, "policy", terrain, seat), settings, players,
        references=references,
    )
    if result["map_hash"] != digest or result["turns"] != 100:
        raise RuntimeError("unexpected held-out map or episode length")
    if snapshots != [p.dump() for p in players.values()]:
        raise RuntimeError("frozen learner mutated")
    return dict(seed=seed, mode=mode, seat=seat, policy=policy,
                checkpoint=str(checkpoint) if checkpoint else None, rival=str(rival) if rival else None,
                result=result)


def _rank(rows):
    focal = [r["result"]["factions"][r["seat"]] for r in rows]
    return tuple(fmean(r[k] for r in focal) for k in ("success", "mean_n"))


def _comparisons(rows, modes):
    """Match focal seats within seed and map. Returns from different rewards are incomparable."""
    paired = {}
    for row in rows:
        result, seat = row["result"], row["seat"]
        key = row["seed"], result["map_hash"], seat
        paired.setdefault(key, {})[row["mode"], row["policy"]] = result["factions"][seat]
    pairs = [((mode, "trained"), (mode, other)) for mode in modes
             for other in ("random", "before", "reference")]
    pairs += [((mode, "trained"), (modes[0], "trained")) for mode in modes[1:]]
    report = {}
    for first, second in pairs:
        name = f"{first[0]}/{first[1]} - {second[0]}/{second[1]}"
        report[name] = {}
        for metric in _MEASURES:
            blocks = {}
            for (seed, digest, _), cells in paired.items():
                delta = cells[first][metric] - cells[second][metric]
                blocks.setdefault(seed, {}).setdefault(digest, []).append(delta)
            report[name][metric] = paired_bootstrap(blocks)
    return report


def run(args, dispatch=map):
    if args.output.exists() and any(args.output.iterdir()):
        raise FileExistsError("use an empty experiment directory")
    seeds, modes = args.seeds, args.modes
    if len(set(seeds)) != len(seeds) or len(seeds) < 2 or len(set(modes)) != len(modes):
        raise ValueError("cross-play requires distinct modes and at least two unique seeds")
    if args.episodes < 1:
        raise ValueError("expected positive training budget")
    hashes = _maps(args.binary, args.validation, args.test)
    runs = list(product(modes, seeds))
    folders = {(m, s): args.output / m / str(s) for m, s in runs}
    tr.save(args.output / "design.json", dict(
        seeds=seeds, modes=modes, train=_TRAIN, validation=args.validation, test=args.test,
        hashes=hashes, success=SUCCESS, rotations=args.rotations, episodes=args.episodes,
        selection=["success", "mean_n", "earliest"], identity=tr.identity(args.binary),
    ))
    list(dispatch(_fit, [(args.binary, folders[m, s], s, m, args.episodes) for m, s in runs]))
    print("Training complete", flush=True)
    jobs = []
    for mode, seed in runs:
        for i, terrain, seat in product(range(1, args.episodes + 1), args.validation, range(args.rotations)):
            checkpoint = folders[mode, seed] / f"checkpoint-{i}.json"
            jobs.append((args.binary, "validation", seed, mode, terrain, hashes[terrain], seat,
                         "trained", checkpoint, None))
    validation = list(dispatch(_play, jobs))
    tr.save(args.output / "validation.json", validation)
    selected = {}
    for key in runs:
        candidates = [folders[key] / f"checkpoint-{i}.json" for i in range(1, args.episodes + 1)]
        selected[key] = max(candidates, key=lambda p: _rank(
            [r for r in validation if r["checkpoint"] == str(p)]))
    tr.save(args.output / "selected.json", {m: {s: str(selected[m, s]) for s in seeds} for m in modes})
    print("Selection frozen", flush=True)
    jobs = []
    for (mode, seed), terrain, seat, policy in product(runs, args.test, range(args.rotations), _POLICIES):
        checkpoint = selected[mode, seed] if policy in ("cross", "trained", "against_reference") else None
        rival_seed = seeds[(seeds.index(seed) + 1) % len(seeds)]
        rival = selected[mode, rival_seed] if policy == "cross" else None
        jobs.append((args.binary, "test", seed, mode, terrain, hashes[terrain], seat,
                     policy, checkpoint, rival))
    rows = list(dispatch(_play, jobs))
    tr.save(args.output / "test.json", rows)
    tr.save(args.output / "paired.json", _comparisons(rows, modes))
    print("Results saved in", args.output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seeds", type=int, nargs="+", default=[42, 43])
    parser.add_argument("--episodes", type=int, default=2)
    parser.add_argument("--validation", type=int, nargs="+", default=[2119])
    parser.add_argument("--test", type=int, nargs="+", default=[2120])
    parser.add_argument("--rotations", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--modes", nargs="+", choices=("balanced", "gold", "sum", "geometric"),
                        default=["balanced"])
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs == 1:
        run(args)
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            run(args, pool.map)


if __name__ == "__main__":
    main()
