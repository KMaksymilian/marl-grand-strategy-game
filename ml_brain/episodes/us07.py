"""Budgeted US-07 series. See the pre-test amendment in docs/rl/protocol.md."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from . import eval_protocol as protocol
from . import faction_marl as fm
from .journal import _file_sha256
from .td_experiment import _fit, _metadata
from .td_matrix import atomic_json, digest, freeze
from .training import Settings

PROFILE = "thesis500"


def plan(binary, config):
    p = config["profiles"][PROFILE]
    splits = p["maps"]
    settings = Settings(seed=config["training_seeds"][0], self_play=True, scenario=p["scenario"],
                        horizon=500, profile="faction-economy-v1", candidate_limit=9,
                        train_maps=tuple(r["seed"] for r in splits["train"]), train_world_seed=None)
    meta = _metadata(binary, settings)
    for path in (Path(__file__), Path(fm.__file__), Path(__file__).with_name("eval_summary.py"),
                 protocol.CONFIG, protocol.ROOT / "docs/rl/protocol.md"):
        meta["source_hashes"][path.relative_to(protocol.ROOT).as_posix()] = _file_sha256(path)
    design = dict(version="US07-minimum-v1", profile=PROFILE, settings=asdict(settings),
                  seeds=config["training_seeds"], episodes=1, train=splits["train"][:1],
                  validation=splits["validation"][:1], test=splits["test"],
                  policies=["self-play", "random", "economic-reference"],
                  rotations=[i % 5 for i in range(len(splits["test"]))], **meta)
    return design, settings


def requests(binary, settings, design, rosters, split, identifier):
    if split not in ("validation", "test"):
        raise ValueError("invalid evaluation split")
    if set(rosters) != set(design["seeds"]):
        raise ValueError("incomplete training replicates")
    for idx, row in enumerate(design[split]):
        rotation = design["rotations"][idx]
        for seed, roster in rosters.items():
            item = fm.game(binary, settings, PROFILE, split, row, rotation, roster, identifier)
            yield item, dict(policy="self-play", seed=seed, map_seed=row["seed"], rotation=rotation)
        for label, role in (("random", "random"), ("economic-reference", "economic_reference")):
            item = fm.game(binary, settings, PROFILE, split, row, rotation, (role,) * 5, identifier)
            yield item, dict(policy=label, seed=None, map_seed=row["seed"], rotation=rotation)


def run(binary, out, dispatch, *, test=False):
    config = protocol.load()
    design, settings = plan(binary, config)
    freeze(out / "design.json", design)
    seeds = design["seeds"]
    hashes = {r["seed"]: r["geometry"] for r in design["train"]}
    jobs = [(binary, out / str(s), replace(settings, seed=s), 1, hashes) for s in seeds]
    list(dispatch(_fit, jobs))
    rosters = {s: fm.model_refs(out / str(s) / "checkpoint-1.json", binary) for s in seeds}
    for seed, refs in rosters.items():
        if [r.model_index for r in refs] != list(range(5)) or any(r.source_seed != seed for r in refs):
            raise ValueError("incomplete model roster")
    identifier = digest(design)
    validation = fm.execute(out / "validation", list(requests(
        binary, settings, design, rosters, "validation", identifier)), dispatch)
    if len(validation) != len(seeds) + 2 or any(
            not c["result"]["frozen"] or c["result"]["turns"] != 500 for c in validation):
        raise ValueError("incomplete frozen validation")
    selected = dict(design=identifier, validation=[c["game_id"] for c in validation],
                    models={str(s): fm.roster_identity(refs) for s, refs in rosters.items()})
    freeze(out / "selected.json", selected)
    print("Validated and frozen:", digest(selected), flush=True)
    if test:
        from .eval_summary import summarize
        games = list(requests(binary, settings, design, rosters, "test", digest(selected)))
        rows = fm.execute(out / "test", games, dispatch)
        atomic_json(out / "summary.json", summarize(rows))
        print("Completed", len(rows), "US-07 games", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--test", action="store_true", help="open sealed 500-turn test after validation")
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs) as pool:
        run(args.binary, args.output, pool.map, test=args.test)
