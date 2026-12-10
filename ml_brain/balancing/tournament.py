"""Rotate pairs of strategies through both seats of a two-nation scenario."""

from collections import defaultdict
from itertools import combinations
from pathlib import Path

from .parameters import rules_digest
from .policies import PROFILES
from .runner import Case, Experiment, write_json


def tournament(
    experiment: Experiment, rules: Path, scenarios: list[Path], profiles: list[str],
    seeds: list[int], turns: int,
) -> dict:
    if not scenarios or len({path.name for path in scenarios}) != len(scenarios):
        raise ValueError("the tournament needs scenarios with distinct filenames")
    if len(set(profiles)) != len(profiles) or not 2 <= len(profiles) or set(profiles) - set(PROFILES):
        raise ValueError("choose at least two unique strategy profiles")
    if turns < 1 or not seeds or len(set(seeds)) != len(seeds) or any(
        not 0 <= seed < 2**64 for seed in seeds
    ):
        raise ValueError("use a positive horizon and unique unsigned 64-bit seeds")
    cases = [
        Case(scenario, seed, turns, pair, pair, rotation)
        for scenario in scenarios for seed in seeds
        for pair in combinations(profiles, 2) for rotation in range(2)
    ]
    runs = experiment.run(rules, rules_digest(rules), cases)
    standings = defaultdict(lambda: {
        "matches": 0, "settlement_fulfillment_total": 0., "closing_territory_total": 0,
    })
    for row in runs:
        nation, settlement = (row["assignments"][role] for role in ("nation", "settlement"))
        if len(nation) != 2 or len(settlement) != 2:
            raise ValueError("tournament scenarios require two states and two settlements at reset")
        metrics = row["metrics"]
        for actor, profile in nation.items():
            standings[profile]["matches"] += 1
            standings[profile]["closing_territory_total"] += metrics["nation_settlements"].get(actor, 0)
        for actor, profile in settlement.items():
            standings[profile]["settlement_fulfillment_total"] += metrics["settlement_fulfillment"].get(actor, 0)
    summary = {
        profile: {
            "matches": totals["matches"],
            "mean_settlement_fulfillment": totals["settlement_fulfillment_total"] / totals["matches"],
            "mean_closing_territory": totals["closing_territory_total"] / totals["matches"],
        }
        for profile, totals in standings.items()
    }
    report = {"standings": summary, "runs": runs}
    write_json(experiment.output / "tournament.json", report)
    return report
