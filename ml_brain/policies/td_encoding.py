"""Semantic continental features. All inputs are restricted to the faction opening."""

from collections import Counter
from math import fsum, isfinite

from .numeric import ACTION_TYPES
from .plans import Faction, Plan

SCHEMA = "continental-semantic-v1"
_GOODS = (
    "Wood Stone Grain Cattle Fish Dates Clay Limestone Coal IronOre CopperOre TinOre "
    "Bread Meat SmokedFish DateSyrup Planks StoneBricks Bricks Steel Bronze "
    "FortificationComponents Furniture Tools MonumentComponents Beer"
).split()
_BUILDINGS = (
    "bakery blacksmith brewery brickworks bronze_smelter builder carpentry charcoal_kiln "
    "clay_pit date_dryer date_press foundry limestone_quarry logging_camp market mine_coal "
    "mine_copper_ore mine_iron_ore mine_tin_ore monument plantation quarry ranch sawmill "
    "slaughterhouse smokehouse steelworks stonemason wall_1 wall_2 wall_3 warehouse waterfront"
).split()
_DECREES = (
    "agricultural_decree art_patronage craft_reform discipline food_rationing free_trade "
    "games great_construction military_levy mobilization national_fortification "
    "protectionism state_mining"
).split()


def _scale(value, half):
    return value / (value + half)


def _vector(values):
    for index, value in enumerate(values):
        if not isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"invalid {SCHEMA} feature at {index}: {value!r}")
    return tuple(map(float, values))


def state(view: Faction) -> tuple[float, ...]:
    """Pool owned towns without padding. Each good has a prior-demand mask."""
    n = view.nation
    towns = view.settlements.values()
    population = sum(t["population"] for t in towns)
    gold = n["treasury"] + sum(t["gold"] for t in towns)
    reports = [t["last_turn"] for t in towns if t.get("last_turn")]
    workforce = sum(t["workforce"]["available"] for t in towns)
    happy = [t for t in towns if "happiness" in t]
    values = [
        1 - n["turn"] / view.turn_limit, n["tax_rate"], _scale(view.p0, 400),
        _scale(population, view.p0), _scale(gold / max(1, population), 1000),
        _scale(n["treasury"], 100000), _scale(len(towns), 4),
        _scale(sum(len(t["buildings"]) for t in towns), 10),
        _scale(sum(len(t["projects"]) for t in towns), 5),
        _scale(sum(t["workforce"]["requested"] for t in towns), max(1, workforce)),
        len(happy) / max(1, len(towns)),
        fsum(t["happiness"] * t["population"] for t in happy) / max(1, population * 100),
        min((t["happiness"] for t in happy), default=0) / 100,
        len(reports) / max(1, len(towns)),
        _scale(sum(r["happiness"]["demographics"]["grew"] for r in reports), 40),
        _scale(sum(r["happiness"]["demographics"]["emigrated"] for r in reports), 40),
    ]
    for good in _GOODS:
        required = sum(r["population_required"].get(good, 0) for r in reports)
        consumed = sum(r["population_consumed"].get(good, 0) for r in reports)
        values.extend((
            _scale(sum(t["inventory"]["stored"].get(good, 0) for t in towns), 4000),
            _scale(n["stock"].get(good, 0), 4000),
            _scale(sum(t["needs_per_turn"].get(good, 0) for t in towns), 4000),
            bool(required), min(1, consumed / max(1, required)),
            _scale(sum(r["produced"].get(good, 0) for r in reports), 4000),
        ))
    available = Counter()
    for c in view.contexts:
        available.update(c.candidates.get("actions", {}).keys())
        if c.candidates.get("construct"):
            available["construct"] += 1
    values.extend(bool(available[k]) for k in ACTION_TYPES[1:])
    return _vector(values)


def action(view: Faction, plan: Plan) -> tuple[float, ...]:
    """Pool command families and arguments. Presence masks separate zero from absent."""
    families, buildings, goods, decrees = Counter(), Counter(), Counter(), Counter()
    order = Counter()
    features = {}
    n = view.nation

    def add(key, value):
        features.setdefault(key, []).append(value)

    for cmd in plan.nation.actions:
        families[cmd["type"]] += 1
        if "rate" in cmd:
            add("tax", cmd["rate"])
        if "decree" in cmd:
            decree = cmd["decree"]
            decrees[decree] += 1
            add("upkeep", _scale(n["decrees"]["upkeep"][decree], 80))
        if "target" in cmd or "proposer" in cmd:
            target = str(cmd.get("target", cmd.get("proposer")))
            relation = n["diplomacy"]["relations"].get(target, {})
            add("relation", _scale(max(0, n["turn"] - relation.get("since_turn", n["turn"])), 10))
            add("neutral", relation.get("relation", {}).get("state") == "neutral")
        if "treaty" in cmd:
            add("alliance", cmd["treaty"] == "alliance")
        if "accept" in cmd:
            add("accept", cmd["accept"])
        if "gold" in cmd:
            add("grant", _scale(cmd["gold"], 5))
            for good, amount in cmd["resources"].items():
                goods[good] += 1
                add("transfer", _scale(amount, 5))
            recipient = next(s for s in n["settlements"] if s["settlement_id"] == cmd["settlement_id"])
            add("recipient", _scale(recipient["gold"], 5000))

    for decision in plan.settlements:
        town = view.settlements[decision.settlement_id]
        if decision.actions:
            add("population", _scale(town["population"], 100))
            add("gold", _scale(town["gold"], 5000))
        for cmd in decision.actions:
            families[cmd["type"]] += 1
            if "building_type" in cmd:
                kind = cmd["building_type"]
                buildings[kind] += 1
                blueprint = next(b for b in town["building_types"] if b["building_type"] == kind)
                costs = blueprint["construction_resources"]
                add("materials", _scale(sum(costs.values()), 2000))
                add("duration", _scale(blueprint["construction_turns"], 3))
                add("funded", all(town["inventory"]["stored"].get(k, 0) >= v for k, v in costs.items()))
            if "building_id" in cmd:
                target = next((b for b in town["buildings"] if b["building_id"] == cmd["building_id"]), None)
                if target:
                    buildings[target["building_type"]] += 1
                    add("staff", _scale(target["requested_workers"], 50))
            if "workers" in cmd:
                add("workers", _scale(cmd["workers"], 50))
            if "position" in cmd:
                pos = cmd["position"]
                add("x", _scale(pos["x"], 19))
                add("y", _scale(pos["y"], 19))
                tile = next(t for t in town["territory"] if t["position"] == pos)
                add("coast", tile["coastal"])
            if "receiver_id" in cmd:
                for partner in town["trade_partners"]:
                    if partner["settlement_id"] == cmd["receiver_id"]:
                        add("trade", partner["trade_allowed"])
                        break
            for i, good in enumerate(cmd.get("order", ())):
                order[good] += 1 / (1 + i)
            for offer in cmd.get("offers", ()):
                good = offer["resource"]
                goods[good] += 1
                add("stock", _scale(town["inventory"]["stored"].get(good, 0), 1000))
                add("buy", offer["side"] == "buy")
                add("units", _scale(offer["units"], 5))
                add("price", _scale(offer["price_per_unit"], 5))
                add("value", _scale(offer["units"] * offer["price_per_unit"], 25))
    values = [not families, not plan.nation.actions, _scale(sum(families.values()), 5)]
    values.extend(bool(families[k]) for k in ACTION_TYPES[1:])
    for counter, labels in ((families, ACTION_TYPES[1:]), (buildings, _BUILDINGS),
                            (goods, _GOODS), (order, _GOODS), (decrees, _DECREES)):
        values.extend(_scale(counter[k], 1) for k in labels)
    for name in (
        "tax upkeep relation neutral alliance accept grant transfer recipient population gold "
        "materials duration funded staff workers x y coast trade stock buy units price value"
    ).split():
        rows = features.get(name, ())
        values.extend((bool(rows), fsum(rows) / max(1, len(rows))))
    return _vector(values)
