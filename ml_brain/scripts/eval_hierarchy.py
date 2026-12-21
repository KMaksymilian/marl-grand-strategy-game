"""Reproduce E5 local training or E6 frozen goal ablations on open E0 maps."""

import argparse
import csv
from dataclasses import asdict
from io import StringIO
from pathlib import Path
from statistics import fmean
from time import perf_counter

from ..episodes import eval_protocol, hrl, local_marl
from ..episodes.journal import _file_sha256
from ..episodes.marl import seed_for
from ..episodes.td_experiment import _metadata
from ..episodes.td_matrix import atomic_bytes, atomic_json, digest, read_json
from ..episodes.training import Settings


def design(method, profile, seed, episodes, validation_map, cutoff):
    config = eval_protocol.load()
    spec = config["profiles"][profile]
    if method not in ("local", "hrl") or seed not in config["target_training_seeds"]:
        raise ValueError("expected local or hrl and a preregistered training seed")
    if not 1 <= episodes <= config["budget"]["episodes"]:
        raise ValueError("invalid training budget")
    if cutoff is not None and not 1 <= cutoff < spec["horizon"]:
        raise ValueError("development cutoff must be shorter than the horizon")
    allowed = {r["seed"]: r for r in spec["maps"]["validation"]}
    terrain = next(iter(allowed)) if validation_map is None else validation_map
    if terrain not in allowed:
        raise ValueError("only the chosen profile's open validation maps are allowed")
    settings = Settings(seed=seed, profile="faction-economy-v1", scenario=spec["scenario"],
                        horizon=spec["horizon"], train_world_seed=None,
                        train_maps=tuple(r["seed"] for r in spec["maps"]["train"]))
    # The original E5/E6 experiments used these two fixed streams on map 2119.
    # Every mode, including unconditioned local evaluation, shares them.
    if (profile, terrain) == ("reference100", 2119):
        world, policy = 15823185554609744358, 5002724569312553779
    else:
        world, policy = (seed_for(settings.evaluation_seed, profile, "validation", role, terrain, 0)
                         for role in ("world", "policy"))
    return settings, dict(method=method, profile=profile, episodes=episodes, cutoff=cutoff,
                          settings=asdict(settings), train=spec["maps"]["train"],
                          validation=allowed[terrain], world_seed=world, policy_seed=policy,
                          protocol_sha256=_file_sha256(eval_protocol.CONFIG))


def _row(run_id, split, mode, result):
    factions = result["factions"]
    row = dict(run_id=run_id, split=split, mode=mode, **{k: result[k] for k in (
        "turns", "transitions", "map_seed", "map_hash", "world_seed", "policy_seed")})
    row["local_categories"] = sum(s["categories"] for s in result["settlements"])
    for k in ("manager_segments", "targeted_segments", "attained_segments",
              "mean_time_to_goal", "first_turn_changed_packets_vs_none"):
        row[k] = result.get(k)
    for k in ("mean_g", "mean_n", "mean_reward", "final_p", "population_ratio",
              "critical_deficit_rate", "survived", "success", "production",
              "market_trade_units", "material_loss_units", "lost_settlements"):
        values = [f[k] for f in factions if f[k] is not None]
        row[k] = fmean(values) if values else None
    row["commands"] = sum(f["commands"] for f in factions)
    row["rejected"] = sum(f["rejected"] for f in factions)
    return row


def run(binary, output, *, method, profile="reference100", seed=1001, episodes=1,
        validation_map=None, cutoff=None):
    settings, spec = design(method, profile, seed, episodes, validation_map, cutoff)
    binary, output = Path(binary), Path(output)
    hierarchical = method == "hrl"
    train = hrl.hrl_train_run if hierarchical else local_marl.local_train_run
    identity = hrl.hrl_identity if hierarchical else local_marl.local_identity
    source = dict(implementation=identity(binary, settings), script=_file_sha256(Path(__file__)))
    run_id = digest(dict(design=spec, source=source))
    metadata = _metadata(binary, settings)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("use an empty hierarchy experiment directory")
    output.mkdir(parents=True, exist_ok=True)
    atomic_json(output / "design.json", dict(run_id=run_id, **spec, **source, **metadata))
    start = perf_counter()
    train(binary, output, settings, episodes, cutoff=cutoff)
    training_s = perf_counter() - start
    rows = []
    for i in range(episodes):
        summary = read_json(output / f"summary-{i}.json")
        terrain = spec["train"][i % len(spec["train"])]
        if (summary["map_hash"] != terrain["geometry"] or summary["turns"] != (cutoff or settings.horizon)
                or tuple(summary[k] for k in ("map_seed", "world_seed", "policy_seed"))
                != settings.training_seeds(i)):
            raise RuntimeError("unexpected training conditions")
        rows.append(_row(run_id, "train", method, summary))
    checkpoint = output / f"checkpoint-{episodes}.json"
    checkpoint_sha = _file_sha256(checkpoint)
    inputs = (spec["validation"]["seed"], spec["world_seed"], spec["policy_seed"])
    if hierarchical:
        cfg, towns, managers, _, _, _ = hrl.load_hrl_checkpoint(checkpoint, binary)
        validation = hrl.compare_goals(binary, output, *inputs, cfg, towns, managers, cutoff=cutoff)
        if set(validation) != set(hrl.MODES):
            raise RuntimeError("incomplete set of goal comparisons")
    else:
        cfg, towns, _ = local_marl.load_local_checkpoint(checkpoint, binary, expected_cutoff=cutoff)
        with (output / "validation.jsonl").open("x", encoding="utf-8") as log:
            result = local_marl.local_episode(binary, *inputs, cfg, towns, cutoff=cutoff, log=log)
        atomic_json(output / "validation.json", result)
        validation = {"local": result}
    for mode, result in validation.items():
        if (result["map_hash"] != spec["validation"]["geometry"]
                or tuple(result[k] for k in ("map_seed", "world_seed", "policy_seed")) != inputs
                or result["turns"] != (cutoff or settings.horizon)):
            raise RuntimeError("unexpected validation conditions")
        rows.append(_row(run_id, "validation", mode, result))
    if cfg != settings or _file_sha256(checkpoint) != checkpoint_sha:
        raise RuntimeError("checkpoint or settings changed during evaluation")
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=tuple(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    atomic_bytes(output / "results.csv", stream.getvalue().encode("utf-8"))
    atomic_json(output / "results.json", rows)
    manifest = dict(run_id=run_id, **spec, **source, **metadata,
                    checkpoint=checkpoint.name, checkpoint_sha256=checkpoint_sha,
                    results_sha256=_file_sha256(output / "results.csv"),
                    training_s=training_s, elapsed_s=perf_counter() - start)
    atomic_json(output / "manifest.json", manifest)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=("local", "hrl"), required=True)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", choices=tuple(eval_protocol.PROFILES), default="reference100")
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--validation-map", type=int)
    parser.add_argument("--cutoff", type=int, help="shorten training and validation for smoke checks")
    args = parser.parse_args()
    rows = run(**vars(args))
    print(f"{len(rows)} development games recorded in {args.output}")


if __name__ == "__main__":
    main()
