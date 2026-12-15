"""Economic diagnostics from one confirmed settlement cycle, never policy input."""

from collections import defaultdict
from dataclasses import dataclass
from math import fsum, isclose, isfinite, prod

from ..contracts import JsonObject, TurnResponse, TurnState


def _amount(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected nonnegative whole resource units")
    return value


def _needs(reports: list[JsonObject]) -> JsonObject:
    weighted = defaultdict(list)
    people = defaultdict(int)
    local = []
    for report in reports:
        if not report or not all(isinstance(report.get(k), dict)
                                 for k in ("population_required", "population_consumed")):
            raise ValueError("missing consumption telemetry, rebuild simulation_bridge")
        # No population changes between consumption and the demographic update.
        count = _amount(report["happiness"]["demographics"]["opening_population"])
        for good, required in report["population_required"].items():
            if not _amount(required):
                continue
            if count == 0:
                raise ValueError("demand without population")
            # InventoryTurnReport::from_allocations stores positive grants only.
            consumed = _amount(report["population_consumed"].get(good, 0))
            share = min(1.0, consumed / required)
            weighted[good].append(share * count)
            people[good] += count
            local.append(share)

    coverage = {k: fsum(weighted[k]) / people[k] for k in sorted(weighted)}
    worst = min(coverage.values(), default=0.0)
    mean = fsum(coverage.values()) / max(1, len(coverage))
    return dict(n=(mean + worst) / 2, coverage=coverage, no_demand=not coverage,
                min_coverage=worst, worst_local=min(local, default=None))


@dataclass(frozen=True)
class RewardCalculator:
    """Per-turn scalarization, project v1. Gold targets are per resident."""

    g_target: float = 1000.0
    p_target: float = 1.2
    mode: str = "balanced"
    weights: tuple[float, float, float] = (0.30, 0.45, 0.25)
    minimum_share: float = 0.5

    def __post_init__(self):
        if self.mode not in ("gold", "sum", "geometric", "balanced"):
            raise ValueError("unknown reward mode")
        if not all(isfinite(x) and x > 0 for x in (self.g_target, self.p_target, *self.weights)):
            raise ValueError("targets and weights must be positive and finite")
        if len(self.weights) != 3 or not isclose(fsum(self.weights), 1.0, rel_tol=1e-12):
            raise ValueError("expected three weights summing to one")
        if not 0 <= self.minimum_share <= 1:
            raise ValueError("minimum share must be in [0,1]")

    def _combine(self, g: float, n: float, p: float) -> float:
        values = (g, n, p)
        if self.mode == "gold":
            return g
        if self.mode == "sum":
            return min(1.0, fsum(x * w for x, w in zip(values, self.weights)))
        geometric = prod(x ** w for x, w in zip(values, self.weights))
        if self.mode == "geometric":
            return geometric
        return (1 - self.minimum_share) * geometric + self.minimum_share * min(values)

    def __call__(self, opening: TurnState, response: TurnResponse, nation_id: int,
                 p0: int) -> JsonObject:
        if not _amount(p0):
            raise ValueError("initial population must be positive")
        before = {s["settlement_id"] for s in opening.nation_observations[nation_id]["settlements"]}
        extinct = nation_id in response.lifecycle["extinct_nation_ids"]
        nation = None if extinct else response.state.nation_observations[nation_id]
        # Conquests precede allocation and taxation. Use the resulting owner's accounts.
        after = {s["settlement_id"] for s in nation["settlements"]} if nation else set()
        towns = [response.state.settlement_observations[i] for i in sorted(after)]
        reports = [s["last_turn"] for s in towns]
        needs = _needs(reports)
        population = sum(_amount(s["population"]) for s in towns)
        treasury = _amount(nation["treasury"]) if nation else 0
        settlement_gold = sum(_amount(s["gold"]) for s in towns)
        gold = treasury + settlement_gold
        ratio = population / p0
        per_capita = gold / population if population else None
        g = min(1.0, per_capita / self.g_target) if population else 0.0
        p = min(1.0, ratio / self.p_target)
        happiness = None
        if population:
            happiness = fsum(s["population"] * s["happiness"] for s in towns) / population
            if not isfinite(happiness):
                raise ValueError("nonfinite happiness")
        else:
            needs["n"] = 0.0

        demographics = [r["happiness"]["demographics"] for r in reports]
        national = nation["last_turn"] if nation else None
        upkeep = (national["decree_upkeep"]["gold_paid"] + national["military"]["upkeep"]["gold_paid"]
                  if national else None)
        return dict(
            reward=self._combine(g, needs["n"], p) if population else 0.0, g=g, p=p, **needs,
            population=population, population_ratio=ratio, gold=gold, gold_per_capita=per_capita,
            treasury=treasury, settlement_gold=settlement_gold, happiness=happiness, extinct=extinct,
            income=sum(r["happiness"]["gold_income"] for r in reports), upkeep=upkeep,
            lost_settlements=len(before - after), gained_settlements=len(after - before),
            demographic_delta=sum(d["grew"] - d["emigrated"] for d in demographics),
            acquired_population=sum(response.state.settlement_observations[i]["population"]
                                    for i in after - before),
            market_trades=sum(r["market_trades"] for r in reports),
            production=sum(sum(r["produced"].values()) for r in reports),
            buildings=sum(len(s["buildings"]) for s in towns),
        )
