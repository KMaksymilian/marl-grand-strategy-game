"""Seeded role-specific profiles for headless balancing experiments."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from heapq import heappop, heappush
from math import ceil, isfinite
from pathlib import Path
from random import Random
import tomllib

from ..contracts import (
    Action, DecisionContext, JsonObject, NationChoice, NationObservation,
    SettlementChoice, SettlementObservation,
)
from ..policies.agents import NationAgent, SettlementAgent
from ..policies.codec import MAX_ACTIONS
from ..policies.reference import (
    _active_buildings, _production_plan, _purchase, _recipes, _sell_surplus,
    _recipe_change, _stock_targets, _worker_changes,
)

# Material quantities in observations follow core/src/economy/mod.rs.
_MATERIAL_UNITS = 100
_TREATS_FROM = {
    "trade_agreement": {"neutral"},
    "alliance": {"neutral", "trade_agreement"},
    "peace": {"war"},
}
_BIOMES = {
    "lowland": ("desert", "grassland", "forest", "rainforest"),
    "plains": ("desert", "grassland", "forest", "forest"),
    "highland": ("hills", "hills", "taiga", "taiga"),
    "mountain": ("tundra", "tundra", "snow", "snow"),
}
_MOISTURE = ("dry", "normal", "humid", "wet")
_TRADE_STATS = {"caravan_slots", "offer_slots", "caravan_cargo", "open_offer_units"}


@dataclass(frozen=True)
class Profile:
    """Utility weights and budget parameters for one play style."""

    reserve_turns: int = 3
    industry: float = 1.0
    construction: float = 1.0
    trade: float = 1.0
    defense: float = 0.3
    offense: float = 0.0
    diplomacy: float = 0.5
    tax_rate: float = 0.1
    upkeep_turns: int = 4
    gold_reserve: int = 100

    def __post_init__(self) -> None:
        for field in ("reserve_turns", "upkeep_turns", "gold_reserve"):
            value = getattr(self, field)
            if type(value) is not int or value < (0 if field == "gold_reserve" else 1):
                raise ValueError(f"{field} must be a nonnegative gold reserve or a positive turn count")
        for field in ("industry", "construction", "trade", "defense", "offense", "diplomacy", "tax_rate"):
            value = getattr(self, field)
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError(f"{field} must be a finite nonnegative number")
        if self.tax_rate > 1:
            raise ValueError("tax_rate must be at most one")


_DEFAULTS = {
    "balanced": Profile(),
    "economy": Profile(industry=2, construction=1.5, trade=0.6, tax_rate=0.05),
    "trade": Profile(reserve_turns=2, trade=2.5, diplomacy=1.0, gold_reserve=200),
    "expansion": Profile(construction=2.5, offense=0.7, tax_rate=0.15),
    "military": Profile(defense=2, offense=2, trade=0.5, tax_rate=0.25),
    "defense": Profile(reserve_turns=5, defense=3, diplomacy=1.5, upkeep_turns=6),
    "diplomacy": Profile(diplomacy=3, defense=0.5, trade=1.5),
    "random": Profile(),
    "passive": Profile(),
}
PROFILES = tuple(_DEFAULTS)


@dataclass(frozen=True)
class UnitType:
    equipment: Mapping[str, int]
    attack: int
    defense: int
    gold_upkeep: int
    food_upkeep: int


@dataclass(frozen=True)
class PolicyRules:
    food: frozenset[str]
    building_materials: frozenset[str]
    soldiers_per_unit: int
    units: Mapping[str, UnitType]
    decree_effects: Mapping[str, JsonObject]
    productivity_costs: tuple[int, int]

    @classmethod
    def load(cls, directory: Path) -> "PolicyRules":
        def read(name: str) -> JsonObject:
            with (directory / name).open("rb") as stream:
                return tomllib.load(stream)

        resources = read("resources.toml")["resources"]
        wire = {
            entry: "".join(part.capitalize() for part in resource["id"].split("_"))
            for resource in resources
            for entry in (resource["id"], *resource.get("aliases", ()))
        }
        units = read("units.toml")
        productivity = read("configuration.toml")["economy"]["building_productivity"]
        return cls(
            frozenset(wire[r["id"]] for r in resources if r["category"] in {"raw_food", "processed_food"}),
            frozenset(wire[r["id"]] for r in resources if r["category"] == "construction_material"),
            units["rules"]["soldiers_per_unit"],
            {
                unit["id"]: UnitType(
                    {wire[material]: amount * _MATERIAL_UNITS
                     for material, amount in unit.get("equipment", {}).items()},
                    unit["attack"], unit["defense"], unit["gold_upkeep"],
                    unit["food_upkeep"] * _MATERIAL_UNITS,
                )
                for unit in units["units"]
            },
            {decree["id"]: decree.get("effects", {}) for decree in read("decrees.toml")["decrees"]},
            (productivity["full_productivity_cost"], productivity["zero_productivity_cost"]),
        )


@dataclass(frozen=True)
class Investment:
    action: Action
    cost: Mapping[str, int]
    score: float
    bootstraps: bool
    can_supply: bool


def _choose(actions: list[Action], context: DecisionContext, randomized: bool) -> NationChoice:
    available = [action for action in actions if action["type"] in context.allowed_action_types]
    if randomized:
        # Pick within the same feasible proposals, including the option to abstain.
        return Random(context.policy_seed).choice(
            [{"kind": "abstain"}] + [{"kind": "actions", "actions": [a]} for a in available]
        )
    return {"kind": "actions", "actions": available[:MAX_ACTIONS]} if available else {"kind": "abstain"}


@dataclass(frozen=True)
class SettlementHeuristic:
    profile: Profile
    rules: PolicyRules
    name: str
    capital_positions: Mapping[int, JsonObject] | None = None

    def decide(self, observation: SettlementObservation, context: DecisionContext) -> SettlementChoice:
        if self.name == "passive":
            return {"kind": "abstain"}
        needs = observation["needs_per_turn"]
        stock = observation["inventory"]["stored"]
        reserve = {material: quantity * self.profile.reserve_turns for material, quantity in needs.items()}
        recipes = _recipes(observation)
        buildings = _active_buildings(observation)
        target = _stock_targets(reserve, recipes, buildings)
        plan, passive = _production_plan(buildings, recipes, target, stock)
        household = dict(reserve)
        staffing = self.staffing(observation, plan, passive, reserve)
        projects = observation["projects"]
        for project in projects:
            for material, quantity in project["remaining_resources"].items():
                reserve[material] = reserve.get(material, 0) + quantity
        investment = self.investment(observation, plan, reserve, context)
        development = []
        if investment is not None:
            affordable = all(stock.get(m, 0) >= q + reserve.get(m, 0) for m, q in investment.cost.items())
            if affordable:
                development.append(investment.action)
            elif investment.can_supply:
                reserve = household
                staffing = self.staffing(observation, plan, passive, reserve, investment.cost)
            for material, quantity in investment.cost.items():
                reserve[material] = reserve.get(material, 0) + quantity
        trade = []
        if self.profile.trade > 0 and observation["trade_partners"]:
            buy_budget = max(0, observation["gold"] - self.profile.gold_reserve)
            shopping = {**observation, "gold": buy_budget}
            target.update({material: max(units, target.get(material, 0)) for material, units in reserve.items()})
            trade = _sell_surplus(observation, reserve) + _purchase(shopping, target)
        secondary = trade + development if self.profile.trade > self.profile.construction else development + trade
        # Staffing releases must precede assignments when the workforce is tight.
        storage = observation["inventory"]["storage_order"]
        preferred = sorted(storage, key=lambda material: (
            material not in needs, material not in target, material not in self.rules.food,
        ))
        order = [] if preferred == storage else [{"type": "set_storage_order", "order": preferred}]
        actions = order + staffing + secondary
        if self.name != "random" and len(actions) > MAX_ACTIONS and trade:
            market_update = trade[0]
            eligible = [action for action in actions if action["type"] in context.allowed_action_types]
            if (
                market_update["type"] in {"publish_market_offers", "clear_market_offers"}
                and market_update in eligible[MAX_ACTIONS:]
                and any(
                    offer["side"] == "sell"
                    and min(offer["units"], stock.get(offer["resource"], 0))
                    > max(0, stock.get(offer["resource"], 0) - needs.get(offer["resource"], 0))
                    for offer in observation["trade"]["market_offers"]
                )
            ):
                # Defer the storage order before dropping a staffing change.
                # Keep any plantation already scheduled and preserve releases before assignments.
                scheduled = eligible[:MAX_ACTIONS]
                if order and order[0] in scheduled:
                    scheduled.remove(order[0])
                else:
                    for index in reversed(range(len(scheduled))):
                        if scheduled[index].get("building_type") != "plantation":
                            scheduled.pop(index)
                            break
                actions = scheduled + [market_update]
        return _choose(actions, context, self.name == "random")

    def staffing(
        self, observation: SettlementObservation, plan: list[tuple[JsonObject, JsonObject]],
        passive: list[JsonObject], reserve: dict[str, int],
        construction: Mapping[str, int] | None = None,
    ) -> list[Action]:
        needs = observation["needs_per_turn"]
        stock = observation["inventory"]["stored"]
        inventory = observation["inventory"]
        space_ratio = (inventory["capacity"] - inventory["stored_total"]) / max(1, inventory["capacity"])
        daily = Counter(needs)
        blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
        tiles = {(t["position"]["x"], t["position"]["y"]): t for t in observation["territory"]}
        conversion = Counter()
        for building, recipe in plan:
            for m, amount in recipe["outputs"].items():
                if m in needs:
                    share = min(1, max(0, needs[m] - conversion[m]) / amount) if amount else 0
                    for material, quantity in recipe["inputs"].items():
                        daily[material] += ceil(quantity * share)
                    conversion[m] += amount
        previous = observation["last_turn"] or {}
        last_inputs = previous.get("production_consumed", {})
        for material, quantity in last_inputs.items():
            daily[material] = max(daily[material], needs.get(material, 0) + quantity)
        for building, recipe in plan:
            for material, amount in recipe["outputs"].items():
                if material not in daily:
                    market = self.profile.trade if observation["trade_partners"] else 0
                    industry = self.profile.industry if material in self.rules.building_materials else 0.0
                    # Restrict discretionary output when stocks already occupy most storage.
                    daily[material] = ceil(amount * min(1, space_ratio * max(market / 3, industry / 3)))
        wanted = {
            material: max(0, amount + (reserve.get(material, amount) - stock.get(material, 0)) / 2)
            for material, amount in daily.items()
        }
        for material, quantity in (construction or {}).items():
            goal = reserve.get(material, 0) + quantity
            wanted[material] = max(
                wanted.get(material, 0),
                daily.get(material, 0) + (goal - stock.get(material, 0)) / 2,
            )
        inputs = {material: max(0, amount - needs.get(material, 0)) for material, amount in stock.items()}
        local_inputs = _usable_local_inputs(observation)
        for project in observation["projects"]:
            for material, quantity in project["remaining_resources"].items():
                inputs[material] = max(0, inputs.get(material, 0) - quantity)
                local_inputs[material] = max(0, local_inputs.get(material, 0) - quantity)

        spare = observation["workforce"]["available"]
        targets = []
        switches = []
        for building, recipe in plan:
            capacity = building["max_workers"]
            position = building["position"]
            tile = tiles.get((position["x"], position["y"]))
            blueprint = blueprints[building["building_type"]]
            yield_factor = _existing_efficiency(building, blueprint, tile) * (1 - observation["nation"]["tax_rate"])
            workers = 0
            if capacity and yield_factor > 0:
                benefit = max((wanted.get(m, 0) / q for m, q in recipe["outputs"].items() if q > 0), default=0)
                workers = min(capacity, spare, ceil(benefit * capacity / yield_factor))
                serves_households = any(m in needs for m in recipe["outputs"])
                for material, quantity in recipe["inputs"].items():
                    if quantity > 0:
                        available = inputs.get(material, 0)
                        if serves_households:
                            # The domain splits scarce stock between household and recipe requests.
                            available = max(available, local_inputs.get(material, 0))
                        workers = min(workers, available * capacity // quantity)
                for material, quantity in recipe["inputs"].items():
                    allocated = ceil(quantity * workers / capacity)
                    inputs[material] = max(0, inputs.get(material, 0) - allocated)
                    if material in local_inputs:
                        local_inputs[material] = max(0, local_inputs[material] - allocated)
                    reserve[material] = reserve.get(material, 0) + allocated
                for material, units in recipe["outputs"].items():
                    planned = units * yield_factor * workers / capacity
                    wanted[material] = max(0, wanted.get(material, 0) - planned)
            spare -= workers
            targets.append((building, workers))
            if workers:
                switches.extend(_recipe_change(building, recipe))
        for building in passive:
            workers = min(spare, building["max_workers"], building["requested_workers"])
            spare -= workers
            targets.append((building, workers))
        return _worker_changes(targets) + switches

    def investment(
        self, observation: SettlementObservation, plan: list[tuple[JsonObject, JsonObject]],
        reserve: Mapping[str, int], context: DecisionContext,
    ) -> Investment | None:
        if (
            self.profile.construction == 0
            or observation["projects"] or observation["next_project_id"] is None
            or "construct" not in context.allowed_action_types
        ):
            return None

        blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
        counts = Counter(entry["building_type"] for entry in observation["buildings"])
        stock = observation["inventory"]["stored"]
        needs = observation["needs_per_turn"]
        workforce = observation["workforce"]
        local_inputs = _usable_local_inputs(observation)
        tiles = {_position(tile): tile for tile in observation["territory"]}
        potential: Counter[str] = Counter()
        primary: Counter[str] = Counter()
        kept = 1 - observation["nation"]["tax_rate"]
        for building, recipe in plan:
            blueprint = blueprints[building["building_type"]]
            efficiency = _existing_efficiency(building, blueprint, tiles.get(_position(building)))
            for material, units in recipe["outputs"].items():
                potential[material] += units * efficiency
                if not recipe["inputs"]:
                    primary[material] += units * efficiency * kept

        sites = [tile for tile in observation["territory"] if tile["buildable"]]
        deposits = {tile.get("deposit") for tile in observation["territory"] if tile["elevation"] != "ocean"}
        capital = (self.capital_positions or {}).get(observation["settlement_id"])
        if capital is None:
            capital = next(
                (b["position"] for b in observation["buildings"] if b["building_type"] == "capital"), None,
            )
        locations = productive_locations = None
        if capital is not None:
            origin = capital["x"], capital["y"]
            land = tuple((x, y, tile["elevation"]) for (x, y), tile in tiles.items() if tile["elevation"] != "ocean")
            observed = {_position(b): b["location_productivity"] for b in observation["buildings"]}
            blocked = frozenset(site for site, factor in observed.items() if factor == 0)
            locations = _location_estimates(origin, land, self.rules.productivity_costs, blocked)
            productive_locations = _productive_locations(
                origin, land, self.rules.productivity_costs, locations, observed, blocked,
            )
        bootstrapping = not any(potential.values())
        candidates: list[Investment] = []
        for identifier, blueprint in sorted(blueprints.items()):
            rules = blueprint.get("passive_rules") or {}
            if isinstance(rules.get("upgrade"), dict):
                continue
            limit = rules.get("limit")
            if limit:
                count = sum(
                    number for kind, number in counts.items()
                    if ((blueprints.get(kind, {}).get("passive_rules") or {}).get("limit") or {}).get("group")
                    == limit["group"]
                )
                if count >= limit["maximum"]:
                    continue
            base_cost = blueprint["construction_resources"]
            if sum(needed + reserve.get(m, 0) for m, needed in base_cost.items()) > observation["inventory"]["capacity"]:
                continue
            site = _best_site(sites, blueprint, deposits, productive_locations if blueprint["recipes"] else locations)
            if site is None:
                continue
            tile, efficiency = site
            # Compare expected useful output with local recurring demand and installed capacity.
            score = 0.0
            starter = 0.0
            capacity = blueprint["max_workers"]
            if capacity and workforce["available"] > workforce["requested"]:
                free = workforce["available"] - workforce["requested"]
                for recipe in blueprint["recipes"]:
                    inputs = recipe["inputs"]
                    missing = (
                        (m, needed) for m, needed in inputs.items()
                        if stock.get(m, 0) < needed + needs.get(m, 0) and potential[m] < needed
                    )
                    serves_households = any(m in needs for m in recipe["outputs"])
                    # Estimate a partial input share only when local production
                    # can supply a good that the recipe shares with households.
                    input_share = min((
                        min(1.0, local_inputs.get(m, 0) / (needed + needs[m]))
                        if serves_households and m in needs else 0.0
                        for m, needed in missing
                    ), default=1.0)
                    if input_share <= 0:
                        continue
                    utility = 0.0
                    household = 0.0
                    for material, units in recipe["outputs"].items():
                        demand = max(needs.get(material, 0), reserve.get(material, 0) / self.profile.reserve_turns)
                        if material in self.rules.building_materials:
                            demand = max(demand, units * self.profile.industry / 3)
                        if demand:
                            uncovered = max(0, demand - potential[material])
                            utility += min(uncovered, units) / demand
                        if bootstrapping and not inputs and needs.get(material, 0) > 0:
                            output = units * efficiency * min(capacity, free) / capacity
                            household += min(1, output / needs[material])
                    score = max(score, utility * efficiency * input_share * min(capacity, free) / capacity)
                    starter = max(starter, household)
            existing = observation["passive_building_effects"]
            for modifier in blueprint.get("stat_modifiers", ()):
                stat = modifier["stat"]
                base = modifier["base_amount"]
                if stat in _TRADE_STATS and observation["trade_partners"]:
                    score += self.profile.trade * min(1, base / max(1, base + existing["trade"].get(stat, 0)))
                elif stat == "housing_capacity" and observation["population"] >= existing["housing_capacity"]:
                    score += float(base > 0)
                elif stat == "inventory_capacity" and observation["inventory"]["stored_total"] * 5 >= observation["inventory"]["capacity"] * 4:
                    score += float(base > 0)
                elif stat == "defense_basis_points" and observation["nation"]["at_war_with"]:
                    score += self.profile.defense * min(1, base / max(1, base + existing["defense_basis_points"]))
            if score <= 0:
                continue
            cost = sum(base_cost.values()) / _MATERIAL_UNITS
            penalty = 1 + blueprint["construction_turns"] + cost / max(1, observation["population"])
            candidates.append(Investment(
                {"type": "construct", "building_type": identifier, "position": tile["position"]},
                base_cost, (starter or score) / penalty, starter > 0,
                all(stock.get(m, 0) >= q + reserve.get(m, 0) or primary[m] > needs.get(m, 0)
                    for m, q in base_cost.items()),
            ))
        affordable = [
            item for item in candidates
            if all(stock.get(m, 0) >= q + reserve.get(m, 0) for m, q in item.cost.items())
        ]
        attainable = [item for item in candidates if item.can_supply]
        return max(affordable or attainable or candidates,
                   key=lambda item: (item.bootstraps, item.score), default=None)


def _usable_local_inputs(observation: SettlementObservation) -> dict[str, int]:
    previous = observation["last_turn"] or {}
    tax = previous.get("production_tax", {})
    stock = observation["inventory"]["stored"]
    return {
        material: min(stock.get(material, 0), max(0, quantity - tax.get(material, 0)))
        for material, quantity in previous.get("produced", {}).items()
        if material in observation["needs_per_turn"]
    }


def _best_site(
    sites: list[JsonObject], blueprint: JsonObject, deposits: set[str | None],
    locations: Mapping[tuple[int, int], tuple[float, int]] | None,
) -> tuple[JsonObject, float] | None:
    required = blueprint.get("required_deposit")
    if blueprint.get("requires_province_deposit") and (required is None or required not in deposits):
        return None
    local = required is not None and not blueprint.get("requires_province_deposit")
    productive = bool(blueprint["recipes"])
    candidates = []
    for tile in sites:
        if blueprint.get("requires_coast") and not tile["coastal"]:
            continue
        if local and tile.get("deposit") != required:
            continue
        x, y = _position(tile)
        efficiency = _efficiency(tile, blueprint.get("biome_efficiencies"))
        location, distance = locations.get((x, y), (0, 0)) if locations is not None else (1, 0)
        if productive:
            exact = tile.get("commute_multiplier")
            if exact is not None:
                location = exact
            efficiency *= location
        if efficiency > 0:
            # Passive effects do not depend on route productivity, so preserve productive land.
            rank = -location if productive else location
            candidates.append((-efficiency, rank, distance, y, x, tile))
    best = min(candidates, key=lambda item: item[:5], default=None)
    return (best[5], -best[0]) if best else None


def _position(item: JsonObject) -> tuple[int, int]:
    return item["position"]["x"], item["position"]["y"]


def _productive_locations(
    capital: tuple[int, int],
    land: tuple[tuple[int, int, str], ...],
    thresholds: tuple[int, int],
    estimates: Mapping[tuple[int, int], tuple[float, int]],
    observed: Mapping[tuple[int, int], float],
    blocked: frozenset[tuple[int, int]],
) -> Mapping[tuple[int, int], tuple[float, int]]:
    if not blocked or capital not in estimates:
        return estimates
    untested = _location_estimates(capital, land, thresholds, frozenset())
    failed = blocked.intersection(untested)
    if not failed:
        return estimates

    # A failed prediction invalidates long extrapolations on this terrain.
    # Explore one step from a measured productive site, on its side of failed sites.
    anchors = {site: factor for site, factor in observed.items() if factor > 0}
    anchors[capital] = 1
    supported = {}
    for site, (estimate, cost) in estimates.items():
        distance, neg_factor = min(
            (_flat_distance(site, anchor), -factor) for anchor, factor in anchors.items()
        )
        if distance <= 14:
            nearest_failure = min(_flat_distance(site, miss) for miss in failed)
            if distance < nearest_failure:
                confidence = nearest_failure / (nearest_failure + distance)
                supported[site] = min(estimate, -neg_factor) * confidence, cost
    return supported


def _flat_distance(first: tuple[int, int], second: tuple[int, int]) -> int:
    dx, dy = abs(first[0] - second[0]), abs(first[1] - second[1])
    return 10 * max(dx, dy) + 4 * min(dx, dy)


@lru_cache(maxsize=256)
def _location_estimates(
    capital: tuple[int, int], land: tuple[tuple[int, int, str], ...], thresholds: tuple[int, int],
    blocked: frozenset[tuple[int, int]],
) -> dict[tuple[int, int], tuple[float, int]]:
    """Estimate yield within the capital's connected elevation band."""
    elevation = {(x, y): level for x, y, level in land}
    if capital not in elevation:
        return dict.fromkeys(elevation, (1, 0))
    full, zero = thresholds
    # Existing zero-yield locations rule out paths through them. Raw slopes are unobserved.
    level = elevation[capital]
    reachable = {position for position, band in elevation.items() if band == level} - blocked
    distances = {capital: 0}
    pending = [(0, capital)]
    while pending:
        cost, pos = heappop(pending)
        if cost != distances[pos]:
            continue
        x, y = pos
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            neighbor = x + dx, y + dy
            if neighbor not in reachable:
                continue
            step = 14 if dx and dy else 10
            new_cost = cost + step
            if new_cost < distances.get(neighbor, zero):
                distances[neighbor] = new_cost
                heappush(pending, (new_cost, neighbor))
    return {pos: (min(1, (zero - cost) / (zero - full)), cost) for pos, cost in distances.items()}


def _existing_efficiency(building: JsonObject, blueprint: JsonObject, tile: JsonObject | None) -> float:
    biome_factor = _efficiency(tile, blueprint.get("biome_efficiencies")) if tile else 1
    return biome_factor * building["location_productivity"]


def _efficiency(tile: JsonObject, efficiencies: dict[str, int] | None) -> float:
    if efficiencies is None:
        return 1
    biome = _BIOMES[tile["elevation"]][_MOISTURE.index(tile["moisture"])]
    return efficiencies.get(biome, 0) / 100


@dataclass(frozen=True)
class NationHeuristic:
    profile: Profile
    rules: PolicyRules
    name: str

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice:
        if self.name == "passive":
            return {"kind": "abstain"}
        actions: list[Action] = []
        stock = observation["stock"]
        military = observation["military"]
        reserves = sum(stock.get(material, 0) for material in self.rules.food)
        relations = {
            int(nation): state["relation"]["state"] for nation, state in observation["diplomacy"]["relations"].items()
        }
        war = any(relation == "war" for relation in relations.values())
        if plan := self.diplomacy(observation, relations, context):
            actions.append(plan)
        if self.profile.offense > 0 or war:
            if plan := self.mobilize(observation, relations, reserves):
                actions.append(plan)

        tax = self.profile.tax_rate
        if observation["stock_total"] * 10 >= observation["stock_capacity"] * 9:
            tax *= 0.25
        if abs(observation["tax_rate"] - tax) >= 1e-6:
            actions.append({"type": "set_tax_rate", "rate": tax})
        recruit = any(
            action["type"] == "recruit_units" and "recruit_units" in context.allowed_action_types
            for action in actions
        )
        if not recruit:
            if plan := self.decree(observation):
                actions.append(plan)
            if plan := self.subsidy(observation, reserves, military):
                actions.append(plan)
        return _choose(actions, context, self.name == "random")

    def diplomacy(
        self, observation: NationObservation, relations: dict[int, str], context: DecisionContext,
    ) -> Action | None:
        diplomacy = observation["diplomacy"]
        preferences = ["trade_agreement"]
        if self.profile.diplomacy >= 1.5:
            preferences.insert(0, "alliance")
        if self.profile.offense < 1:
            preferences.insert(0, "peace")
        if "respond_to_proposal" in context.allowed_action_types:
            for treaty in preferences:
                eligible = sorted(
                    p["from"] for p in diplomacy["incoming_proposals"]
                    if p["answerable"] and p["treaty"] == treaty and relations.get(p["from"]) in _TREATS_FROM[treaty]
                )
                if eligible:
                    return {"type": "respond_to_proposal", "proposer": eligible[0], "treaty": treaty, "accept": True}
        forces = sum(army["soldiers"] for army in observation["military"]["armies"])
        if self.profile.offense >= 1 and forces >= self.rules.soldiers_per_unit:
            candidates = [
                target for target, relation in relations.items()
                if relation in {"neutral", "embargo"} and target not in diplomacy["warning_period"]
            ]
            if (
                "declare_war" in context.allowed_action_types and candidates
                and "war" not in relations.values() and observation["war_weariness"] == 0
                and observation["treasury"] >= self.profile.upkeep_turns * observation["military"]["gold_upkeep"]
            ):
                return {"type": "declare_war", "target": min(candidates)}
        if "propose_treaty" not in context.allowed_action_types or self.profile.diplomacy == 0:
            return None
        pending = {p["to"] for p in diplomacy["outgoing_proposals"]}
        pending.update(p["from"] for p in diplomacy["incoming_proposals"])
        for treaty in preferences:
            if treaty == "trade_agreement" and self.profile.diplomacy < 1:
                continue
            targets = sorted(
                target for target, relation in relations.items()
                if relation in _TREATS_FROM[treaty] and target not in pending
                # Break simultaneous proposal ties without sharing private policies.
                and (treaty == "peace" or observation["nation_id"] < target)
            )
            if targets:
                return {"type": "propose_treaty", "target": targets[context.turn % len(targets)], "treaty": treaty}
        return None

    def mobilize(self, observation: NationObservation, relations: dict[int, str], food: int) -> Action | None:
        military = observation["military"]
        armies = military["armies"]
        settlements = observation["settlements"]
        threatened = [s for s in settlements if s["under_attack"]]
        if threatened:
            target = min(threatened, key=lambda s: (s["garrison"], s["settlement_id"]))["province_id"]
            idle = [a for a in armies if a["province_id"] != target and a["destination"] is None and a["movement"] > 0]
            if idle:
                strongest = max(idle, key=lambda a: (a["soldiers"], -a["army_id"]))
                return {"type": "move_army", "army_id": strongest["army_id"], "province_id": target}
        if self.profile.offense > 0:
            own = {s["province_id"] for s in settlements}
            enemy = {
                row["province_id"] for row in observation["troops"] if row["province_id"] not in own
                and observation["turn"] - row["observed_turn"] <= self.profile.reserve_turns
                and any(relations.get(sighting["nation_id"]) == "war" for sighting in row["troops"])
            }
            enemy.update(
                row["province_id"] for row in observation.get("foreign_settlements", ())
                if relations.get(row["nation_id"]) == "war"
            )
            for army in armies:
                targets = enemy - {army["province_id"]}
                if targets and army["destination"] is None and army["movement"] > 0:
                    return {"type": "move_army", "army_id": army["army_id"], "province_id": min(targets)}
        if military["recruitments"] or not settlements:
            return None
        if self.profile.offense == 0 and self.profile.defense < 1 and not threatened:
            return None
        if len(armies) >= max(1, round(self.profile.defense + self.profile.offense)):
            return None
        candidates = []
        size = self.rules.soldiers_per_unit
        turns = self.profile.upkeep_turns
        for unit_id, unit in self.rules.units.items():
            if any(observation["stock"].get(m, 0) < q for m, q in unit.equipment.items()):
                continue
            if food < turns * (military["food_upkeep"] + size * unit.food_upkeep):
                continue
            gold = turns * (military["gold_upkeep"] + size * unit.gold_upkeep)
            if observation["treasury"] < gold + self.profile.gold_reserve:
                continue
            score = self.profile.offense * unit.attack + self.profile.defense * unit.defense
            candidates.append((score, -gold, unit_id))
        eligible = [
            s for s in settlements if s["population"] >= size
            and military["conscription"].get(str(s["settlement_id"]), {}).get("available", 0) >= size
        ]
        if not candidates or not eligible:
            return None
        settlement = max(eligible, key=lambda s: (s["under_attack"], s["population"], -s["settlement_id"]))
        return {"type": "recruit_units", "unit": max(candidates)[2], "units": 1, "settlement_id": settlement["settlement_id"]}

    def decree(self, observation: NationObservation) -> Action | None:
        decrees = observation["decrees"]
        if decrees["used_slots"] >= decrees["slots"]:
            return None
        turns = max(self.profile.upkeep_turns, decrees["minimum_active_turns"])
        demand = observation["military"]["gold_upkeep"] + sum(
            decrees["upkeep"].get(decree, 0) for decree in decrees["states"]
        )
        available = observation["treasury"] - self.profile.gold_reserve
        candidates = []
        for decree, upkeep in sorted(decrees["upkeep"].items()):
            if decree in decrees["states"] or available < turns * (demand + upkeep):
                continue
            effects = self.rules.decree_effects.get(decree, {})
            score = (
                self.profile.trade * (1 - effects.get("tariff_multiplier", 1) + effects.get("caravan_speed", 0))
                - self.profile.construction * effects.get("construction_cost", 0)
                + self.profile.industry * sum(entry["change"] for entry in effects.get("production", ()))
                + self.profile.defense * (1 - effects.get("morale_loss_multiplier", 1))
                + effects.get("happiness", 0) / 50
                + self.profile.offense * (effects.get("conscription_pool_multiplier", 1) - 1)
            )
            if score > 0:
                candidates.append((score / (1 + upkeep), decree))
        return {"type": "enact_decree", "decree": max(candidates)[1]} if candidates else None

    def subsidy(self, observation: NationObservation, food: int, military: JsonObject) -> Action | None:
        settlements = observation["settlements"]
        if not settlements:
            return None
        settlement = min(settlements, key=lambda s: (not s["under_attack"], s["gold"], s["settlement_id"]))
        upkeep = military["gold_upkeep"] + sum(
            observation["decrees"]["upkeep"].get(decree, 0) for decree in observation["decrees"]["states"]
        )
        ceiling = max(0, observation["treasury"] - self.profile.upkeep_turns * upkeep - self.profile.gold_reserve)
        gold = max(0, min(ceiling, self.profile.gold_reserve - settlement["gold"], 2**32 - 1))
        stock = observation["stock"]
        left = min(settlement["free_capacity"], max(0, food - military["food_upkeep"] * self.profile.upkeep_turns))
        resources = {}
        if observation["stock_total"] * 2 >= observation["stock_capacity"] or settlement["under_attack"]:
            for material in sorted(self.rules.food):
                units = min(left, stock.get(material, 0), settlement["population"] * _MATERIAL_UNITS)
                if units:
                    resources[material] = units
                    left -= units
        if gold or resources:
            return {"type": "subsidize", "settlement_id": settlement["settlement_id"], "gold": gold, "resources": resources}
        return None


def make_agents(
    rules_directory: Path | None = None,
    overrides: Mapping[str, Mapping[str, float | int]] | None = None,
    *,
    capital_positions: Mapping[int, JsonObject] | None = None,
) -> tuple[dict[str, NationAgent], dict[str, SettlementAgent]]:
    """Build fresh registries. Read the trial's rules wherever the observations omit them."""
    directory = Path(__file__).resolve().parents[2] if rules_directory is None else Path(rules_directory)
    rules = PolicyRules.load(directory)
    overrides = overrides or {}
    if set(overrides) - set(PROFILES):
        raise ValueError("unknown balancing profile override")
    profiles = {name: replace(profile, **overrides.get(name, {})) for name, profile in _DEFAULTS.items()}
    return (
        {name: NationHeuristic(profile, rules, name) for name, profile in profiles.items()},
        {name: SettlementHeuristic(profile, rules, name, capital_positions) for name, profile in profiles.items()},
    )
