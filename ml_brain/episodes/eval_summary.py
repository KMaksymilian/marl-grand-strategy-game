"""Paired whole-roster statistics for the E7 minimum 500-turn design."""
from math import isfinite
from statistics import fmean, median, stdev

from . import eval_protocol
from .td_metrics import paired_bootstrap


CONTROLS = ("random", "economic-reference")
METRICS = (
    "mean_n", "critical_deficit_rate", "mean_g", "mean_p", "final_p",
    "population_ratio", "survived", "success", "lost_settlements", "production",
    "material_loss_units", "market_trades", "market_trade_units",
    "mean_reward", "total_return", "discounted_return",
)


def _seat_value(faction, name):
    if name == "population_ratio" and faction["reason"] == "eliminated":
        return 0.
    value = faction.get(name)
    if name in ("survived", "success"):
        if type(value) is not bool:
            raise ValueError(f"missing or invalid flag {name}")
    elif type(value) not in (float, int) or not isfinite(value):
        raise ValueError(f"missing or nonfinite metric {name}")
    return value


def _game_means(result, horizon):
    seats = result["factions"]
    if result["turns"] != horizon or len(seats) != 5:
        raise ValueError("expected a complete five-seat game")
    for seat in seats:
        if (seat["reason"] not in ("horizon", "eliminated")
                or seat["survived"] != (seat["reason"] == "horizon")
                or seat["reason"] == "horizon" and seat["decisions"] != horizon
                or not 1 <= seat["decisions"] <= horizon):
            raise ValueError("invalid or truncated faction history")
        if not seat.get("loss_detail_complete") or not seat.get("trade_detail_complete"):
            raise ValueError("incomplete loss or trade telemetry")
    return {name: fmean(_seat_value(seat, name) for seat in seats) for name in METRICS}


def _distribution(values):
    return dict(count=len(values), mean=fmean(values), median=median(values), sd=stdev(values))


def summarize(rows):
    """Validate all physical games before producing tables and paired CIs.

    The rotation is fixed by map order. Each baseline is simulated once per
    map, then paired with each independent self-play run on that map.
    """
    config = eval_protocol.load()
    profile = config["profiles"]["thesis500"]
    seeds = config["training_seeds"]
    maps = {row["seed"]: (i % 5, row["geometry"])
            for i, row in enumerate(profile["maps"]["test"])}
    policies = ("self-play", *CONTROLS)
    expected = {(policy, seed, terrain) for policy in policies for terrain in maps
                for seed in (seeds if policy == "self-play" else [None])}
    games, streams = {}, {}
    for row in rows:
        terrain, result = row["map_seed"], row["result"]
        key = row["policy"], row["seed"], terrain
        if key not in expected or key in games:
            raise ValueError("duplicate or unexpected physical game")
        rotation, geometry = maps[terrain]
        if (row["rotation"] != rotation or result["map_seed"] != terrain
                or result["map_hash"] != geometry):
            raise ValueError("map geometry or rotation mismatch")
        stream = result["world_seed"], result["policy_seed"]
        if any(type(s) is not int or s < 0 for s in stream) or streams.setdefault(terrain, stream) != stream:
            raise ValueError("unpaired evaluation seeds")
        games[key] = _game_means(result, profile["horizon"])
    if games.keys() != expected:
        raise ValueError("incomplete crossed evaluation grid")

    descriptive = {}
    for policy in policies:
        group = [metrics for (arm, _, _), metrics in games.items() if arm == policy]
        descriptive[policy] = {m: _distribution([g[m] for g in group]) for m in METRICS}
    paired = {}
    for control in CONTROLS:
        contrast = {}
        for metric in METRICS:
            # Rotation IDs differ across maps. Each already-validated map
            # contributes one matched difference to every resampled seed.
            blocks = {
                seed: {terrain: [games["self-play", seed, terrain][metric]
                                 - games[control, None, terrain][metric]] for terrain in maps}
                for seed in seeds
            }
            contrast[metric] = paired_bootstrap(blocks)
        paired[f"self-play/{control}"] = contrast
    return dict(games=len(games), training_seeds=seeds, maps=list(maps),
                rotations_per_map=1, descriptive=descriptive, paired=paired)
