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


def _material_totals(rows, key):
    totals = defaultdict(int)
    for row in rows:
        for material, amount in row.get(key, {}).items():
            if _amount(amount):
                totals[material] += amount
    return dict(sorted(totals.items()))


def _trade_flows(state: TurnState, nation_id: int) -> JsonObject:
    """Count actual host executions once, never cargo reservation or mirrored returns.

    The host owns the transaction count and undirected volume. For external trades,
    additionally credit the buyer's imports and seller's exports (each side separately,
    not to be added to host volume). Ownership is evaluated at closing: conquests
    precede allocation and trade. Old reports without execution details can still
    supply aggregate volume; their internal/external split is explicitly unavailable.
    """
    owners = {town["settlement_id"]: owner
              for owner, nation in state.nation_observations.items()
              for town in nation["settlements"]}
    internal, external, imports, exports = (defaultdict(int) for _ in range(4))
    own_reports = []
    split_complete = True
    internal_count = external_count = 0
    for host_id, town in state.settlement_observations.items():
        report = town["last_turn"]
        if not report:
            raise ValueError("missing closing turn report")
        host_owner = owners[host_id]
        if host_owner == nation_id:
            own_reports.append(report)
        count = _amount(report["market_trades"])
        executions = report.get("market_executions", [])
        if count and "market_executions" not in report:
            # Old bridge: cannot infer counterpart, or direction, from volume.
            split_complete = False
            continue
        if count != len(executions):
            raise ValueError("market execution count does not match host report")
        totals = defaultdict(int)
        for execution in executions:
            units = _amount(execution["units"])
            good = execution["resource"]
            sender_owner = owners[execution["caravan_sender_id"]]
            side = execution["side"]
            if not units or side not in ("buy", "sell"):
                raise ValueError("invalid market execution")
            totals[good] += units
            if host_owner == sender_owner:
                if host_owner == nation_id:
                    internal[good] += units
                    internal_count += 1
                continue
            if host_owner == nation_id:
                external[good] += units
                external_count += 1
            buyer, seller = (host_owner, sender_owner) if side == "buy" else (sender_owner, host_owner)
            if buyer == nation_id:
                imports[good] += units
            if seller == nation_id:
                exports[good] += units
        if dict(totals) != report.get("market_trade_units", {}):
            raise ValueError("market execution units do not match host report")

    volume_complete = all(not r["market_trades"] or "market_trade_units" in r for r in own_reports)
    def complete(value):
        return value if split_complete else None

    return dict(
        market_trade_units_by_good=(_material_totals(own_reports, "market_trade_units")
                                    if volume_complete else None),
        trade_detail_complete=split_complete,
        internal_market_trades=complete(internal_count),
        external_market_trades_host=complete(external_count),
        internal_trade_units_by_good=complete(dict(sorted(internal.items()))),
        external_trade_units_host_by_good=complete(dict(sorted(external.items()))),
        external_import_units_by_good=complete(dict(sorted(imports.items()))),
        external_export_units_by_good=complete(dict(sorted(exports.items()))),
    )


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
        warehouse_losses = _material_totals(reports, "lost")
        tax_losses = {} if extinct else (national or {}).get("taxes", {}).get("stock_lost")
        total_losses = _material_totals([{"lost": warehouse_losses}, {"lost": tax_losses or {}}], "lost")
        loss_complete = (all("lost" in r for r in reports)
                         and tax_losses is not None)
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
            production_by_good=_material_totals(reports, "produced"),
            population_consumed_by_good=_material_totals(reports, "population_consumed"),
            population_required_by_good=_material_totals(reports, "population_required"),
            material_losses_by_good=total_losses if loss_complete else None,
            warehouse_losses_by_good=warehouse_losses if all("lost" in r for r in reports) else None,
            tax_stock_losses_by_good=tax_losses,
            loss_detail_complete=loss_complete,
            **_trade_flows(response.state, nation_id),
            buildings=sum(len(s["buildings"]) for s in towns),
        )
