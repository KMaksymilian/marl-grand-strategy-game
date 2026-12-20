"""Frozen faction MARL rosters: five independent models, rotations and cross-play.

Uses the same V3 turn barrier and TD-FALCON runner as the flat RL experiment.
The unit of training is one seed/run, not each of its five learners. A development
run compares on the validation split and is not a generalization test.
"""
from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from itertools import product
from pathlib import Path
from statistics import fmean

from . import eval_protocol, training as tr
from .journal import _file_sha256
from .marl import seed_for
from .td_experiment import _fit, _metadata
from .td_matrix import Game, MatrixJournal, atomic_json, digest, export_csv, freeze
from .td_metrics import paired_bootstrap


@dataclass(frozen=True)
class ModelRef:
    checkpoint: Path
    checkpoint_sha256: str
    model_index: int
    source_seed: int
    source_method: str

    def identity(self):
        return dict(checkpoint=self.checkpoint_sha256, model=self.model_index,
                    source_seed=self.source_seed, source_method=self.source_method)


def model_refs(checkpoint, binary):
    checkpoint = Path(checkpoint)
    expected = _file_sha256(checkpoint)
    settings, models, _ = tr.load(checkpoint, binary, evaluation=True)
    if _file_sha256(checkpoint) != expected:
        raise ValueError("checkpoint changed while loading")
    method = "self-play" if settings.self_play else "solo"
    return tuple(ModelRef(checkpoint, expected, index, settings.seed, method)
                 for index in range(len(models)))


def rotate_roster(roster, rotation):
    """Move slot i to seat (i+rotation)%5 without changing the model index."""
    if len(roster) != 5 or type(rotation) is not int or not 0 <= rotation < 5:
        raise ValueError("expected five roster slots and rotation 0..4")
    return tuple(roster[(seat - rotation) % 5] for seat in range(5))


def load_roster(binary, settings, roster):
    """Load exactly the requested independent model index for each learned seat."""
    if len(roster) != settings.nations or settings.nations != 5:
        raise ValueError("expected five seats")
    loaded, used, players = {}, set(), {}
    baselines = {"random": [], "economic_reference": [], "reference": [], "pass": []}
    for seat, ref in enumerate(roster):
        if isinstance(ref, str):
            if ref not in baselines:
                raise ValueError("unknown baseline")
            baselines[ref].append(seat)
            continue
        if not isinstance(ref, ModelRef):
            raise ValueError("expected a ModelRef or baseline")
        key = (ref.checkpoint_sha256, ref.model_index)
        if key in used:
            raise ValueError("same trained learner requested twice")
        used.add(key)
        if ref.checkpoint not in loaded:
            if _file_sha256(ref.checkpoint) != ref.checkpoint_sha256:
                raise ValueError("checkpoint changed after planning")
            loaded[ref.checkpoint] = (ref.checkpoint_sha256, tr.load(ref.checkpoint, binary, evaluation=True))
            if _file_sha256(ref.checkpoint) != ref.checkpoint_sha256:
                raise ValueError("checkpoint changed while loading")
        expected_sha, (saved, models, _) = loaded[ref.checkpoint]
        if expected_sha != ref.checkpoint_sha256:
            raise ValueError("inconsistent SHA for cached checkpoint")
        if (replace(saved, seed=settings.seed, self_play=settings.self_play) != settings
                or saved.seed != ref.source_seed
                or ("self-play" if saved.self_play else "solo") != ref.source_method
                or not 0 <= ref.model_index < len(models)):
            raise ValueError("incompatible checkpoint settings or model reference")
        players[seat] = models[ref.model_index]
    if len({id(p) for p in players.values()}) != len(players):
        raise ValueError("shared learner instance")
    return players, baselines


def roster_identity(roster):
    return [ref.identity() if isinstance(ref, ModelRef) else ref for ref in roster]


@dataclass(frozen=True)
class Play:
    binary: Path
    settings: tr.Settings
    terrain: int
    geometry: str
    world_seed: int
    policy_seed: int
    roster: tuple


def play_roster(job):
    players, roles = load_roster(job.binary, job.settings, job.roster)
    snapshots = {i: p.dump() for i, p in players.items()}
    result = tr.episode(job.binary, job.terrain, job.world_seed, job.policy_seed,
                        job.settings, players, references=roles["reference"],
                        passes=roles["pass"], economic_heuristics=roles["economic_reference"])
    if result["map_hash"] != job.geometry or result["turns"] != job.settings.horizon:
        raise RuntimeError("unexpected map geometry or game length")
    if snapshots != {i: p.dump() for i, p in players.items()}:
        raise RuntimeError("frozen learner mutated")
    return dict(result, roster=roster_identity(job.roster), frozen=True)


def game(binary, settings, namespace, split, map_row, rotation, roster, design_id):
    placed = rotate_roster(roster, rotation)
    terrain = map_row["seed"]
    world = seed_for(settings.evaluation_seed, namespace, split, "world", terrain, rotation)
    policy = seed_for(settings.evaluation_seed, namespace, split, "policy", terrain, rotation)
    spec = dict(design=design_id, profile=settings.profile, horizon=settings.horizon, split=split,
                terrain=terrain, geometry=map_row["geometry"], world_seed=world, policy_seed=policy,
                rotation=rotation, roster=roster_identity(placed))
    return Game(spec, Play(binary, settings, terrain, map_row["geometry"], world, policy, placed))


def _physical(job):
    path, item = job
    return MatrixJournal(path).run(item, play_roster)


def execute(path, requests, dispatch=map):
    """Preserve logical comparison cells while deduplicating identical games."""
    path = Path(path)
    games, cells = {}, []
    for item, cell in requests:
        games.setdefault(item.key, item)
        cells.append(dict(cell, game_id=item.key))
    if len({digest(c) for c in cells}) != len(cells):
        raise ValueError("duplicate logical comparison cell")
    freeze(path / "cells.json", cells)
    journal = MatrixJournal(path / "games")
    expected = list(games.values())
    list(dispatch(_physical, [(journal.path, item) for item in journal.missing(expected)]))
    rows = journal.collect(expected)
    atomic_json(path / "results.json", rows)
    export_csv(path / "results.csv", rows)
    index = {row["game_id"]: row["result"] for row in rows}
    return [dict(cell, result=index[cell["game_id"]]) for cell in cells]


def select_checkpoints(rows, seeds, anchors):
    """Rank each independent run on validation only: success, N, earliest."""
    selected = {}
    for method, seed in product(("solo", "self-play"), seeds):
        def rank(anchor):
            cells = [c for c in rows if (c["method"], c["source_seed"], c["anchor"]) == (method, seed, anchor)]
            if not cells or any(c["split"] != "validation" for c in cells):
                raise ValueError("missing candidate or non-validation selection data")
            metrics = [c["result"]["factions"][i] for c in cells for i in c["focal_seats"]]
            return fmean(m["success"] for m in metrics), fmean(m["mean_n"] for m in metrics), -anchor
        selected[method, seed] = max(anchors, key=rank)
    return selected


def comparison_rosters(solo, self_play, seeds, *, economy):
    """All roster slots carry the actual model IDs, never implicit index zero."""
    seeds = tuple(seeds)
    for i, seed in enumerate(seeds):
        rival = seeds[(i + 1) % len(seeds)]
        a, b = self_play[seed], self_play[rival]
        one, other = solo[seed][0], solo[rival][0]
        if len(a) != 5 or len(b) != 5:
            raise ValueError("incomplete self-play checkpoint")
        yield seed, rival, "solo-random", (one, *(["random"] * 4)), (0,)
        # Every index is evaluated with identical opponents, then each full
        # roster is rotated; this separates individual from collective effects.
        for model in range(5):
            yield seed, rival, f"self-{model}-random", (a[model], *(["random"] * 4)), (0,)
        yield seed, rival, "self-play", a, tuple(range(5))
        yield seed, rival, "cross-self", tuple(a[j] if j % 2 == 0 else b[j] for j in range(5)), (0, 2, 4)
        yield seed, rival, "cross-solo", (one, other, "random", "random", "random"), (0,)
        yield seed, rival, "solo-v-self", (one, *b[1:]), (0,)
        yield seed, rival, "random", ("random",) * 5, tuple(range(5))
        yield seed, rival, "reference-outside-profile", ("reference",) * 5, tuple(range(5))
        if economy:
            yield seed, rival, "economic-reference", ("economic_reference",) * 5, tuple(range(5))
            yield seed, rival, "self-v-economic-reference", (a[0], *("economic_reference",) * 4), (0,)


def summarize(rows):
    metrics = ("success", "survived", "mean_g", "mean_n", "final_p", "population_ratio",
               "critical_deficit_rate", "production", "material_loss_units", "market_trade_units",
               "lost_settlements", "mean_reward")
    result = {}
    for policy in sorted({c["policy"] for c in rows}):
        group = [c for c in rows if c["policy"] == policy]
        # Each unique physical seat contributes once to the descriptive table.
        focal = {(c["game_id"], i): c["result"]["factions"][i] for c in group for i in c["focal_seats"]}
        values = {k: [m.get(k) for m in focal.values() if m.get(k) is not None] for k in metrics}
        result[policy] = dict(unique_games=len({c["game_id"] for c in group}), seats=len(focal),
                              **{k: fmean(v) if v else None for k, v in values.items()})
    return result


def paired(rows):
    """Compare matched blocks, separating index-zero, all-roster, and per-model estimates.

    Focal contrasts match seat 0 *before rotation*. For the per-model contrast,
    all five self-play models face Random from the same focal seat and are averaged
    within each training-seed/map/rotation block, not treated as five replicates.
    A whole-roster contrast averages all five seats within a game.
    """
    cells = {}
    for c in rows:
        key = (c["source_seed"], c["map_hash"], c["rotation"])
        factions = c["result"]["factions"]
        group = cells.setdefault(key, {})
        if c["policy"] in group:
            raise ValueError("duplicate comparison cell")
        group[c["policy"]] = factions[c["rotation"]]["mean_n"]
        group[f"{c['policy']}:all-roster"] = fmean(m["mean_n"] for m in factions)
    comparisons = (
        ("model0-focal:self-play/solo-random", "self-play", "solo-random"),
        ("model0-focal:self-play/random", "self-play", "random"),
        ("model0-focal:cross-self/cross-solo", "cross-self", "cross-solo"),
        *((f"model{i}-focal:self-{i}-random/solo-random", f"self-{i}-random", "solo-random")
          for i in range(5)),
        ("all-five-models-v-random:average-focal/solo-random", "self-focal-average", "solo-random"),
        ("model0-focal:self-play/economic-reference", "self-play", "economic-reference"),
        ("all-roster:self-play/random", "self-play:all-roster", "random:all-roster"),
        ("all-roster:self-play/economic-reference", "self-play:all-roster", "economic-reference:all-roster"),
    )
    report = {}
    for policies in cells.values():
        candidates = [policies.get(f"self-{i}-random") for i in range(5)]
        if all(v is not None for v in candidates):
            policies["self-focal-average"] = fmean(candidates)
    for label, first, second in comparisons:
        if not all(first in c and second in c for c in cells.values()):
            continue
        blocks = {}
        for (seed, map_hash, rotation), measures in cells.items():
            blocks.setdefault(seed, {}).setdefault(map_hash, {})[rotation] = measures[first] - measures[second]
        report[label] = paired_bootstrap(blocks)
    return report


def design(args):
    config = eval_protocol.load()
    p = config["profiles"][args.profile]
    budget = config["budget"]
    seeds = tuple(args.seeds or config["training_seeds"])
    episodes = budget["episodes"] if args.episodes is None else args.episodes
    rotations = tuple(range(args.rotations or 5))
    if args.validation_maps is not None and not 1 <= args.validation_maps <= len(p["maps"]["validation"]):
        raise ValueError("invalid validation map count")
    maps = p["maps"]["validation"][:args.validation_maps]
    if (len(seeds) < 2 or len(set(seeds)) != len(seeds) or not set(seeds) <= set(config["target_training_seeds"])
            or not 1 <= episodes <= budget["episodes"] or not 1 <= len(rotations) <= 5 or not maps):
        raise ValueError("invalid training seeds or budget")
    if args.sealed:
        if (not set(config["training_seeds"]) <= set(seeds) or episodes != budget["episodes"]
                or len(rotations) != 5 or maps != p["maps"]["validation"] or args.policies):
            raise ValueError("sealed evaluation requires full preregistered budget")
    anchors = sorted({i for i in budget["validation_checkpoints"] if i <= episodes} | {episodes})
    settings = tr.Settings(scenario=p["scenario"], horizon=p["horizon"], profile=args.plan_profile,
                           train_maps=tuple(r["seed"] for r in p["maps"]["train"]), train_world_seed=None,
                           vigilance=tuple(args.vigilance), candidate_limit=args.candidate_limit)
    spec = dict(version="E4-faction-marl-v1", profile=args.profile, sealed=args.sealed, seeds=seeds,
                episodes=episodes, rotations=rotations, anchors=anchors, train=p["maps"]["train"],
                validation=maps, comparison=p["maps"]["test"] if args.sealed else maps,
                comparison_split="test" if args.sealed else "validation-reused-development",
                policies=args.policies, settings=asdict(settings), protocol_sha256=_file_sha256(eval_protocol.CONFIG),
                **_metadata(args.binary, settings))
    spec["source_hashes"]["ml_brain/episodes/faction_marl.py"] = _file_sha256(Path(__file__))
    return spec, settings


def run(args, dispatch=map):
    spec, settings = design(args)
    out = Path(args.output)
    freeze(out / "design.json", spec)
    design_id = digest(spec)
    seeds, anchors = spec["seeds"], spec["anchors"]
    folders = {(method, seed): out / method / str(seed) for method, seed in product(("solo", "self-play"), seeds)}
    jobs = [(args.binary, folder, replace(settings, seed=seed, self_play=method == "self-play"), spec["episodes"],
             {r["seed"]: r["geometry"] for r in spec["train"]}) for (method, seed), folder in folders.items()]
    list(dispatch(_fit, jobs))
    requests = []
    for (method, seed), folder in folders.items():
        for anchor in anchors:
            cp = folder / f"checkpoint-{anchor}.json"
            refs = model_refs(cp, args.binary)
            roster = refs if method == "self-play" else (refs[0], *(["random"] * 4))
            for row, rotation in product(spec["validation"], spec["rotations"]):
                item = game(args.binary, settings, spec["profile"], "validation", row, rotation, roster, design_id)
                requests.append((item, dict(method=method, source_seed=seed, anchor=anchor,
                                            split="validation", rotation=rotation,
                                            focal_seats=list(range(5)) if method == "self-play" else [rotation])))
    validated = execute(out / "selection", requests, dispatch)
    selected = select_checkpoints(validated, seeds, anchors)
    chosen = {key: model_refs(folders[key] / f"checkpoint-{anchor}.json", args.binary) for key, anchor in selected.items()}
    freeze(out / "selected.json", {f"{m}/{s}": dict(anchor=selected[m,s], path=str(refs[0].checkpoint),
                                                       models=roster_identity(refs)) for (m,s), refs in chosen.items()})
    if args.validation_only:
        return {"selected": len(selected)}
    requests = []
    for seed, rival, policy, roster, focal in comparison_rosters(
            {s: chosen["solo", s] for s in seeds}, {s: chosen["self-play", s] for s in seeds}, seeds,
            economy=settings.profile == "faction-economy-v1"):
        if args.policies and policy not in args.policies:
            continue
        for row, rotation in product(spec["comparison"], spec["rotations"]):
            item = game(args.binary, settings, spec["profile"], spec["comparison_split"], row, rotation, roster, design_id)
            requests.append((item, dict(source_seed=seed, rival_seed=rival, policy=policy, rotation=rotation,
                                        map_hash=row["geometry"], split=spec["comparison_split"],
                                        focal_seats=[(i + rotation) % 5 for i in focal])))
    if not requests:
        raise ValueError("no comparison game selected")
    compared = execute(out / "comparison", requests, dispatch)
    report = dict(split=spec["comparison_split"], logical_cells=len(compared),
                  physical_games=len({c["game_id"] for c in compared}), descriptive=summarize(compared), paired_n=paired(compared))
    atomic_json(out / "report.json", report)
    return report


def main():
    import json
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=tuple(eval_protocol.PROFILES), default="reference100")
    parser.add_argument("--plan-profile", default="faction-economy-v1", choices=("faction-v2", "faction-economy-v1"))
    parser.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--episodes", type=int)
    parser.add_argument("--rotations", type=int, choices=range(1,6))
    parser.add_argument("--validation-maps", type=int)
    parser.add_argument("--vigilance", type=float, nargs=3, default=(.96,.99,0.))
    parser.add_argument("--candidate-limit", type=int, choices=(5,9), default=9)
    parser.add_argument("--policies", nargs="+", help="development-only comparison subset")
    parser.add_argument("--validation-only", action="store_true")
    parser.add_argument("--sealed", action="store_true", help="full preregistered test (expensive)")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    if args.jobs == 1:
        result = run(args)
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            result = run(args, pool.map)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
