"""E3 one-factor-at-a-time TD-FALCON sweep; never simulate sealed test maps."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from statistics import fmean, median
from tempfile import TemporaryDirectory
from time import perf_counter

from ..episodes import eval_protocol, training as tr
from ..episodes.marl import seed_for
from ..episodes.td_experiment import _metadata
from ..episodes.td_matrix import Game, MatrixJournal, atomic_json, canonical, digest, export_csv, freeze, read_json


VARIANTS = {
    "baseline": {},
    "low-vigilance": {"vigilance": (.90, .95, 0.)},
    "slow-decay": {"decay": 1000},
    "five-candidates": {"candidate_limit": 5},
    "low-q": {"q_init": .1},
    "no-update": {"updates": False},
}


def sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def design(config, profile, plan_profile, *, full=False, episodes=None, seeds=None,
           variants=None, rotations=None, validation_maps=None):
    """All available maps are train or validation, fixed by E0; no caller-supplied test seeds."""
    eval_protocol.validate(config)
    p = config["profiles"][profile]
    budget = config["budget"]
    if plan_profile not in ("faction-v2", "faction-economy-v1"):
        raise ValueError("unknown candidate profile")
    if full and any(x is not None for x in (episodes, seeds, variants, rotations, validation_maps)):
        raise ValueError("full sweep must use complete preregistered budget")
    episodes = budget["episodes"] if full else (2 if episodes is None else episodes)
    seeds = config["training_seeds"] if full else ([config["training_seeds"][0]] if seeds is None else seeds)
    variants = list(VARIANTS) if variants is None else list(variants)
    rotations = len(config["rotations"]) if full else (1 if rotations is None else rotations)
    maps = p["maps"]["validation"]
    validation_maps = len(maps) if full else (1 if validation_maps is None else validation_maps)
    if (episodes < 1 or episodes > budget["episodes"] or not seeds
            or len(set(seeds)) != len(seeds) or not set(seeds) <= set(config["target_training_seeds"])
            or not variants or not set(variants) <= VARIANTS.keys() or len(set(variants)) != len(variants)
            or not 1 <= rotations <= len(config["rotations"]) or not 1 <= validation_maps <= len(maps)):
        raise ValueError("invalid development budget or seed/variant subset")
    # For development include the last episode even if it is not in the full selection schedule.
    checkpoints = sorted({c for c in budget["validation_checkpoints"] if c <= episodes} | {episodes})
    train_count = len(seeds) * len(variants) * episodes
    val_count = len(seeds) * (len(variants) * len(checkpoints) + 1) * rotations * validation_maps
    return dict(version="E3-ofat-v2", profile=profile, plan_profile=plan_profile, full=full,
                scenario=p["scenario"], horizon=p["horizon"], seeds=list(seeds),
                train=list(p["maps"]["train"]), validation=list(maps[:validation_maps]),
                rotations=list(config["rotations"][:rotations]), episodes=episodes,
                variants={k: VARIANTS[k] for k in variants}, checkpoints=checkpoints,
                selection=config["selection"], train_games=train_count, validation_games=val_count,
                world_turn_budget=(train_count + val_count) * p["horizon"])


def settings(spec, seed, variant):
    override = spec["variants"].get(variant, {})
    return tr.Settings(seed=seed, scenario=spec["scenario"], horizon=spec["horizon"],
                       profile=spec["plan_profile"], train_maps=tuple(r["seed"] for r in spec["train"]),
                       train_world_seed=None, candidate_limit=override.get("candidate_limit", 9),
                       **{k: v for k, v in override.items() if k != "candidate_limit"})


def telemetry(rows):
    """Selected learner transitions only; ratios are based on examined pairs, not decisions."""
    def values(k):
        return [r[k] for r in rows if r.get(k) is not None]

    def stats(k):
        x = sorted(values(k))
        if not x:
            return None
        return dict(mean=fmean(x), median=median(x), min=x[0], max=x[-1],
                    p95=x[(95 * len(x) + 99) // 100 - 1])

    candidates = sum(values("plans"))
    unknown = sum(values("unknown"))
    rewards = values("reward")
    trailing = 0
    for r in reversed(rewards):
        if r != 0:
            break
        trailing += 1
    return dict(decisions=len(rows), candidates=candidates, unknown=unknown,
                unknown_rate=unknown / candidates if candidates else None,
                zero_rewards=rewards.count(0), trailing_zero_rewards=trailing,
                last_positive_turn=max((r["turn"] for r in rows if r["reward"] > 0), default=None),
                selected_q=stats("q"), candidate_q_mean=stats("q_mean"),
                candidate_q_min=min(values("q_min"), default=None),
                candidate_q_max=max(values("q_max"), default=None), td_error=stats("delta"),
                abs_td_mean=fmean(map(abs, values("delta"))) if values("delta") else None,
                reward=stats("reward"), mean_n=fmean(values("n")) if values("n") else None,
                categories=rows[-1].get("categories") if rows else None,
                peak_model_bytes=max(values("model_bytes"), default=None),
                decision_ms=stats("decision_ms"), generation_ms=stats("generation_ms"))


def _read_rows(path, seats):
    with Path(path).open(encoding="utf-8") as file:
        return [r for line in file if (r := json.loads(line))["nation"] in seats]


def _train(binary, root, spec, seed, variant, workers):
    folder = root / variant / str(seed)
    folder.mkdir(parents=True, exist_ok=True)
    st = settings(spec, seed, variant)
    curves, elapsed = [], 0.
    decisions = 0
    expected = {r["seed"]: r["geometry"] for r in spec["train"]}
    indices = sorted(int(p.stem.split("-")[1]) for p in folder.glob("checkpoint-*.json"))
    if indices != list(range(1, len(indices) + 1)) or len(indices) > spec["episodes"]:
        raise ValueError("unexpected training checkpoint sequence")
    for i in range(spec["episodes"]):
        checkpoint = folder / f"checkpoint-{i + 1}.json"
        summary_path, trace = folder / f"summary-{i}.json", folder / f"train-{i}.jsonl"
        receipt = folder / f"episode-{i}.json"
        if not checkpoint.exists():
            if receipt.exists():
                raise ValueError("missing committed checkpoint")
            # Only publish the checkpoint after its trace and summary. An interruption
            # before this commit point cannot leave an apparently complete episode.
            with TemporaryDirectory(dir=folder) as temp:
                start = perf_counter()
                tr.train_run(binary, Path(temp), st, 1, workers=workers,
                             resume=folder / f"checkpoint-{i}.json" if i else None)
                seconds = perf_counter() - start
                atomic_json(Path(temp) / f"time-{i}.json", seconds)
                for target in (trace, summary_path, folder / f"time-{i}.json", checkpoint):
                    (Path(temp) / target.name).replace(target)
        seconds = read_json(folder / f"time-{i}.json")
        elapsed += seconds
        saved, models, history = tr.load(checkpoint, binary)
        summary = read_json(summary_path)
        if (saved != st or len(history) != i + 1 or history[-1] !=
                {k: v for k, v in summary.items() if k != "factions"} or
                summary["map_hash"] != expected[summary["map_seed"]] or summary["turns"] != spec["horizon"]):
            raise RuntimeError("unexpected training checkpoint, map or horizon")
        row = telemetry(_read_rows(trace, summary["learners"]))
        decisions += row["decisions"]
        if decisions != models[0].steps:
            raise ValueError("training trace does not match checkpoint step count")
        freeze(receipt, dict(checkpoint=sha(checkpoint), summary=sha(summary_path), trace=sha(trace),
                             seconds=seconds))
        curves.append(dict(episode=i + 1, total_decisions=decisions, map_seed=summary["map_seed"],
                           seat=summary["learners"][0], checkpoint=str(checkpoint),
                           checkpoint_sha256=sha(checkpoint), checkpoint_bytes=checkpoint.stat().st_size, **row))
    result = dict(seed=seed, variant=variant, settings=asdict(st), train_seconds=elapsed, curves=curves)
    atomic_json(folder / "curve.json", result)
    return result


def _validation_game(root, spec, run_id, seed, variant, checkpoint, terrain, seat):
    fingerprint = None if variant == "initial" else sha(
        root / variant / str(seed) / f"checkpoint-{checkpoint}.json")
    key = dict(run_id=run_id, profile=spec["profile"], plan_profile=spec["plan_profile"],
               horizon=spec["horizon"], seed=seed, variant=variant, checkpoint=checkpoint,
               checkpoint_sha256=fingerprint, map_seed=terrain["seed"], map_hash=terrain["geometry"],
               focal_seat=seat, world_seed=seed_for(0, "validation", spec["profile"], terrain["seed"], "world"),
               policy_seed=seed_for(0, "validation", spec["profile"], terrain["seed"], seat, "policy"))
    return Game(key, key)


def _evaluate(binary, root, spec, key, workers):
    seed, variant, checkpoint = key["seed"], key["variant"], key["checkpoint"]
    seat = key["focal_seat"]
    if variant == "initial":
        st = settings(spec, seed, "initial")
        model = tr.initial(st)[0]
    else:
        path = root / variant / str(seed) / f"checkpoint-{checkpoint}.json"
        st, models, _ = tr.load(path, binary, evaluation=True)
        if st != settings(spec, seed, variant) or sha(path) != key["checkpoint_sha256"]:
            raise ValueError("validation checkpoint changed")
        model = models[0]
    snapshot = model.dump()
    start = perf_counter()
    result = tr.episode(binary, key["map_seed"], key["world_seed"], key["policy_seed"], st,
                        {seat: model}, workers=workers)
    elapsed = perf_counter() - start
    if snapshot != model.dump():
        raise RuntimeError("frozen learner mutated")
    if result["map_hash"] != key["map_hash"] or result["turns"] != spec["horizon"]:
        raise RuntimeError("unexpected validation geometry or horizon")
    return dict(result, seconds=elapsed, frozen=True)


def select(rows, spec):
    """Checkpoint ranking only from validation; no-update control never wins model selection."""
    def rank(data):
        return (fmean(d["metrics"]["success"] for d in data),
                fmean(d["metrics"]["mean_n"] for d in data))

    choices = []
    expected = {(r["seed"], seat) for r in spec["validation"] for seat in spec["rotations"]}
    if len(rows) != spec["validation_games"]:
        raise ValueError("unexpected validation row count")
    for seed, variant in product(spec["seeds"], (*spec["variants"], "initial")):
        checkpoints = [0] if variant == "initial" else spec["checkpoints"]
        candidates = []
        for checkpoint in checkpoints:
            cell = [r for r in rows if (r["seed"], r["variant"], r["checkpoint"]) == (seed, variant, checkpoint)]
            if len(cell) != len(expected) or {(r["map_seed"], r["seat"]) for r in cell} != expected:
                raise ValueError("missing or duplicate validation cells")
            success, mean_n = rank(cell)
            hashes = {r["checkpoint_sha256"] for r in cell}
            if len(hashes) != 1:
                raise ValueError("checkpoint identity differs between paired validation cells")
            candidates.append(dict(seed=seed, variant=variant, checkpoint=checkpoint,
                                   checkpoint_sha256=hashes.pop(), success=success, mean_n=mean_n))
        choices.append(max(candidates, key=lambda x: (x["success"], x["mean_n"], -x["checkpoint"])))
    scores = {}
    for variant in (*spec["variants"], "initial"):
        v = [r for r in choices if r["variant"] == variant]
        scores[variant] = dict(success=fmean(r["success"] for r in v), mean_n=fmean(r["mean_n"] for r in v))
    eligible = [v for v in spec["variants"] if v != "no-update"]
    recommendation = max(eligible, key=lambda v: (scores[v]["success"], scores[v]["mean_n"])) if eligible else None
    return dict(selection=choices, validation_scores=scores, recommended_variant=recommendation,
                scope="validation-only", development=not spec["full"])


def run(binary, output, spec, *, jobs=1, workers=1):
    if jobs < 1 or workers < 1:
        raise ValueError("positive job and worker counts required")
    # Programmatic callers cannot inject new seeds, changed horizons or test maps
    # into the run after design() has constructed a legal development budget.
    config = eval_protocol.load()
    options = {} if spec["full"] else dict(episodes=spec["episodes"], seeds=spec["seeds"],
                                           variants=list(spec["variants"]), rotations=len(spec["rotations"]),
                                           validation_maps=len(spec["validation"]))
    expected = design(config, spec["profile"], spec["plan_profile"], full=spec["full"], **options)
    if canonical(expected) != canonical(spec):
        raise ValueError("sweep differs from the preregistered train/validation design")
    if jobs > config["budget"]["max_jobs"]:
        raise ValueError("job count exceeds development budget")
    output = Path(output)
    if output.exists() and any(output.iterdir()) and not (output / "design.json").is_file():
        raise FileExistsError("unrecognized sweep output directory")
    output.mkdir(parents=True, exist_ok=True)
    # Persist design before the first world step. Retain the identity of every checkpoint and the sweep source.
    metadata = _metadata(binary, settings(spec, spec["seeds"][0], "initial"))
    manifest = dict(spec, protocol_sha256=sha(eval_protocol.CONFIG), sweep_sha256=sha(Path(__file__)),
                    metadata=metadata, runner_identity=metadata["engine"], workers=workers)
    manifest["run_id"] = digest(manifest)
    freeze(output / "design.json", manifest)
    start = perf_counter()
    train_jobs = list(product(spec["seeds"], spec["variants"]))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        curves = list(pool.map(lambda p: _train(binary, output, spec, *p, workers), train_jobs))
    atomic_json(output / "curves.json", curves)
    validation_jobs = [_validation_game(output, spec, manifest["run_id"], seed, variant, checkpoint, terrain, seat)
                       for seed, variant in product(spec["seeds"], (*spec["variants"], "initial"))
                       for checkpoint in ([0] if variant == "initial" else spec["checkpoints"])
                       for terrain, seat in product(spec["validation"], spec["rotations"])]
    journal = MatrixJournal(output / "validation-games")
    def play(game):
        return journal.run(game, lambda key: _evaluate(binary, output, spec, key, workers))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(play, journal.missing(validation_jobs)))
    records = journal.collect(validation_jobs)
    rows = []
    for record in records:
        key, result = record["spec"], record["result"]
        seat = key["focal_seat"]
        rows.append(dict(key, game_id=record["game_id"], seat=seat, seconds=result["seconds"],
                         metrics=result["factions"][seat]))
    export_csv(output / "validation.csv", records)
    atomic_json(output / "validation.json", rows)
    selected = select(rows, spec)
    selected["run_id"] = manifest["run_id"]
    selection = output / "selected.json"
    selected["elapsed_seconds"] = (read_json(selection)["elapsed_seconds"] if selection.exists()
                                   else perf_counter() - start)
    freeze(selection, selected)
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=tuple(eval_protocol.PROFILES), default="reference100")
    parser.add_argument("--plan-profile", choices=("faction-v2", "faction-economy-v1"), default="faction-v2")
    parser.add_argument("--full", action="store_true", help="complete preregistered E3 sweep; costly")
    parser.add_argument("--episodes", type=int)
    parser.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--variants", choices=tuple(VARIANTS), nargs="+")
    parser.add_argument("--rotations", type=int)
    parser.add_argument("--validation-maps", type=int)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true", help="print the budget; do not start simulation")
    args = parser.parse_args()
    config = eval_protocol.load()
    spec = design(config, args.profile, args.plan_profile, full=args.full, episodes=args.episodes,
                  seeds=args.seeds, variants=args.variants, rotations=args.rotations,
                  validation_maps=args.validation_maps)
    print(json.dumps({k: spec[k] for k in ("profile", "full", "train_games", "validation_games", "world_turn_budget")}), flush=True)
    if not args.dry_run:
        print(json.dumps(run(args.binary, args.output, spec, jobs=args.jobs, workers=args.workers)), flush=True)


if __name__ == "__main__":
    main()
