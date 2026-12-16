"""Per-faction summaries and seed/map inference for paired frozen evaluations."""

from collections import Counter
from math import fsum, isfinite
from random import Random
from statistics import fmean, median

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
        final_buildings=None if eliminated else final.get("buildings"),
        commands=len(outcomes), rejected=sum(rejected.values()), rejection_reasons=dict(rejected),
        mean_q=average("q"), mean_delta=average("delta"), categories=final.get("categories"),
        collisions=total("collisions"), unknown=total("unknown"), plans=total("plans"),
        decision_ms=average("decision_ms"),
    )


def paired_bootstrap(blocks: dict, *, seed: int = 0, draws: int = 2000) -> dict:
    """Percentile 95% CI of paired differences. Group by train seed, map, rotations.

    Average the matched rotations first. Resample seeds then maps within seed
    with replacement, never treating turns or individual seats as independent.
    """
    if not blocks or draws < 2:
        raise ValueError("empty experiment or insufficient draws")
    groups = []
    hashes = set()
    for key in sorted(blocks):
        maps = blocks[key]
        if not maps or not all(maps.values()):
            raise ValueError("each seed needs maps with paired rotations")
        hashes.update(maps)
        group = [fmean(maps[m]) for m in sorted(maps)]
        if not all(map(isfinite, group)):
            raise ValueError("nonfinite paired difference")
        groups.append(group)
    rng = Random(seed)
    estimates = sorted(
        fmean(fmean(rng.choices(group, k=len(group))) for group in rng.choices(groups, k=len(groups)))
        for _ in range(draws)
    )
    tail = int(draws * 0.025)
    return dict(mean=fmean(map(fmean, groups)), low=estimates[tail], high=estimates[-1-tail],
                seeds=len(groups), maps=len(hashes))
