"""Per-faction summaries and seed/map inference for paired frozen evaluations."""

from collections import Counter
from math import fsum, isfinite
from random import Random
from statistics import fmean, median, stdev

from .reward import RewardCalculator

# Prespecified v1 gates, independent of the reward mode. See docs/rl/calibration.md.
SUCCESS = dict(mean_g=0.5, mean_n=0.8, final_p=0.8, critical_deficit_rate=0.2)
CRITICAL_COVERAGE = 0.5
NEUTRAL_HAPPINESS = 50  # settlement_happiness.toml, first non-negative growth band


def summarize(rows: list[dict], horizon: int, gamma: float) -> dict:
    """Summarize one seat. Only elimination implies zero future normalized scores."""
    if not rows or len(rows) > horizon or not 0 <= gamma < 1:
        raise ValueError("invalid episode length or discount")
    final = rows[-1]
    reason = final["reason"]
    if reason not in ("horizon", "eliminated", "cutoff") or any(r["reason"] for r in rows[:-1]):
        raise ValueError("expected exactly one final transition")
    if reason == "horizon" and len(rows) != horizon:
        raise ValueError("missing turns")
    eliminated = reason == "eliminated"
    survived = reason == "horizon"
    denominator = horizon if eliminated else len(rows)
    observed = rows[:-1] if eliminated else rows
    means = {"mean_" + k: fsum(r[k] for r in rows) / denominator for k in ("g", "n", "p", "reward")}
    # Zero coverage after elimination implies a critical deficit on every remaining turn.
    critical = 1 - sum(r["min_coverage"] >= CRITICAL_COVERAGE for r in rows) / denominator
    success = (survived and means["mean_g"] >= SUCCESS["mean_g"]
               and means["mean_n"] >= SUCCESS["mean_n"] and final["p"] >= SUCCESS["final_p"]
               and critical <= SUCCESS["critical_deficit_rate"])
    happiness = [r["happiness"] for r in observed if r["happiness"] is not None]
    goods = {}
    for good in sorted({k for r in observed for k in r["coverage"]}):
        values = [r["coverage"][good] for r in observed if good in r["coverage"]]
        goods[good] = dict(demand_turns=len(values), mean=fmean(values), minimum=min(values),
                           deficit_rate=fmean(v < 1 for v in values))
    outcomes = [out for r in rows for out in r.get("outcomes", ())]
    rejected = Counter(out["error"]["reason"] for out in outcomes if out["status"] == "rejected")

    def average(key):
        values = [r[key] for r in rows if r.get(key) is not None]
        return fmean(values) if values else None

    def total(key):
        return sum(r.get(key, 0) for r in rows)

    def complete_total(key):
        return sum(r[key] for r in rows) if all(r.get(key) is not None for r in rows) else None

    def material_total(key):
        if any(r.get(key) is None for r in rows):
            return None
        result = Counter()
        for r in rows:
            result.update(r[key])
        return dict(sorted(result.items()))

    material_metrics = {key: material_total(key) for key in (
        "production_by_good", "population_consumed_by_good", "population_required_by_good",
        "material_losses_by_good", "warehouse_losses_by_good", "tax_stock_losses_by_good",
        "market_trade_units_by_good", "internal_trade_units_by_good", "external_trade_units_host_by_good",
        "external_import_units_by_good", "external_export_units_by_good",
    )}
    deltas = [abs(r["delta"]) for r in rows if r.get("delta") is not None]
    plan_count = total("plans")

    def units(key):
        values = material_metrics[key]
        return None if values is None else sum(values.values())

    # Compute each scalarization on the same trajectory, not on mean G/N/P:
    # the geometric/minimum reward is nonlinear. This permits baseline reuse.
    reward_modes = {}
    for mode in ("balanced", "gold", "sum", "geometric"):
        combiner = RewardCalculator(mode=mode)
        rewards = [combiner._combine(r["g"], r["n"], r["p"]) for r in rows]
        reward_modes[mode] = dict(mean_reward=fsum(rewards) / denominator,
                                  total_return=fsum(rewards),
                                  discounted_return=fsum(gamma**i * r for i, r in enumerate(rewards)))

    return dict(
        **means, reason=reason, decisions=len(rows), survived=survived, success=success,
        critical_deficit_rate=critical, goods=goods, final_p=final["p"],
        mean_balance=fsum(min(r["g"], r["n"], r["p"]) for r in rows) / denominator,
        total_return=fsum(r["reward"] for r in rows),
        discounted_return=fsum(gamma**i * r["reward"] for i, r in enumerate(rows)),
        final_population=None if eliminated else final["population"],
        population_ratio=None if eliminated else final["population_ratio"],
        min_population=min((r["population"] for r in observed), default=None),
        final_gold=None if eliminated else final["gold"],
        gold_per_capita=None if eliminated else final["gold_per_capita"],
        median_gold=median(r["gold"] for r in observed) if observed else None,
        income=total("income"), upkeep=sum(r.get("upkeep") or 0 for r in rows),
        mean_happiness=fmean(happiness) if happiness else None,
        low_happiness_rate=fmean(v < NEUTRAL_HAPPINESS for v in happiness) if happiness else None,
        lost_settlements=total("lost_settlements"), gained_settlements=total("gained_settlements"),
        acquired_population=total("acquired_population"), demographic_delta=total("demographic_delta"),
        production=total("production"), market_trades=total("market_trades"),
        **material_metrics,
        material_loss_units=units("material_losses_by_good"),
        market_trade_units=units("market_trade_units_by_good"),
        internal_market_trades=complete_total("internal_market_trades"),
        external_market_trades_host=complete_total("external_market_trades_host"),
        internal_trade_units=units("internal_trade_units_by_good"),
        external_trade_units_host=units("external_trade_units_host_by_good"),
        external_import_units=units("external_import_units_by_good"),
        external_export_units=units("external_export_units_by_good"),
        trade_detail_complete=all(r.get("trade_detail_complete", False) for r in rows),
        loss_detail_complete=all(r.get("loss_detail_complete", False) for r in rows),
        reward_modes=reward_modes,
        final_buildings=None if eliminated else final.get("buildings"),
        commands=len(outcomes), rejected=sum(rejected.values()), rejection_reasons=dict(rejected),
        mean_q=average("q"), mean_delta=average("delta"), categories=final.get("categories"),
        mean_abs_delta=fmean(deltas) if deltas else None,
        collisions=total("collisions"), unknown=total("unknown"), plans=plan_count,
        unknown_candidate_rate=total("unknown") / plan_count if plan_count and final.get("q") is not None else None,
        decision_ms=average("decision_ms"),
        mean_generation_ms=average("generation_ms"),
        q_min=min((r["q_min"] for r in rows if r.get("q_min") is not None), default=None),
        q_max=max((r["q_max"] for r in rows if r.get("q_max") is not None), default=None),
        mean_candidate_q=average("q_mean"),
        peak_model_bytes=max((r["model_bytes"] for r in rows if r.get("model_bytes") is not None), default=None),
    )


def paired_bootstrap(blocks: dict, *, seed: int = 0, draws: int = 2000) -> dict:
    """Percentile 95% CI of paired differences. Group by train seed, map, rotations.

    Average matched rotations first. Resample training seeds and common maps
    independently as crossed dimensions; every sampled training seed sees the
    same sampled maps. Reject incomplete grids rather than silently overweighting
    existing cells. Rotation mappings additionally preserve rotation identity.
    """
    if not blocks or draws < 2:
        raise ValueError("empty experiment or insufficient draws")
    groups = []
    hashes = set(next(iter(blocks.values())))
    rotations = None
    for key in sorted(blocks):
        maps = blocks[key]
        if not maps or not all(maps.values()):
            raise ValueError("each seed needs maps with paired rotations")
        if set(maps) != hashes:
            raise ValueError("expected a complete crossed seed/map grid")
        group = []
        for m in sorted(hashes):
            cell = maps[m]
            values = list(cell.values()) if isinstance(cell, dict) else list(cell)
            ids = set(cell) if isinstance(cell, dict) else set(range(len(cell)))
            if rotations is None:
                rotations = ids
            if ids != rotations:
                raise ValueError("rotation sets differ between seed/map cells")
            if not all(map(isfinite, values)):
                raise ValueError("nonfinite paired difference")
            group.append(fmean(values))
        if not all(map(isfinite, group)):
            raise ValueError("nonfinite paired difference")
        groups.append(group)
    rng = Random(seed)
    estimates = []
    for _ in range(draws):
        sampled_seeds = rng.choices(groups, k=len(groups))
        sampled_maps = rng.choices(range(len(hashes)), k=len(hashes))
        estimates.append(fmean(row[m] for row in sampled_seeds for m in sampled_maps))
    estimates.sort()
    tail = int(draws * 0.025)
    differences = [value for group in groups for value in group]
    return dict(mean=fmean(map(fmean, groups)), low=estimates[tail], high=estimates[-1-tail],
                median=median(differences), sd=stdev(differences) if len(differences) > 1 else None,
                seeds=len(groups), maps=len(hashes), rotations=len(rotations))
