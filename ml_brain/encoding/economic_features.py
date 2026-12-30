"""Actor-local economic projections. See docs/rl/03-decyzje-gospodarcze.md for the decision context."""

from math import fsum, isfinite

from ml_brain.encoding.rl.numeric import _scale

RESOURCES = (
    "Wood", "Stone", "Grain", "Cattle", "Fish", "Dates", "Clay", "Limestone", "Coal",
    "IronOre", "CopperOre", "TinOre", "Bread", "Meat", "SmokedFish", "DateSyrup",
    "Planks", "StoneBricks", "Bricks", "Steel", "Bronze", "FortificationComponents",
    "Furniture", "Tools", "MonumentComponents", "Beer",
)


def quantizable(name: str) -> bool:
    return name.startswith("log.")


def _ratio(value, maximum):
    return value / maximum if maximum else 0.0


def _materials(values):
    return {**{key: values.get(key, 0) for key in RESOURCES},
            "Other": sum(v for k, v in values.items() if k not in RESOURCES)}


def _settlement(obs, detailed, last):
    inventory = obs.get("inventory", {})
    workforce = obs.get("workforce", {})
    nation = obs.get("nation", {})
    buildings = obs.get("buildings", ())
    projects = obs.get("projects", ())
    trade = obs.get("trade", {})
    markets = trade.get("known_markets", ())
    counts = dict(
        population=obs.get("population", 0), gold=obs.get("gold", 0),
        capacity=inventory.get("capacity", 0), pending=sum(inventory.get("pending", {}).values()),
        available=workforce.get("available", 0), requested=workforce.get("requested", 0),
        employed=workforce.get("employed", 0), buildings=len(buildings),
        active=sum(b.get("active", False) for b in buildings),
        recipes=sum(b.get("selected_recipe_id") is not None for b in buildings),
        projects=len(projects),
        upgrades=sum(p.get("target", {}).get("kind") == "upgrade" for p in projects),
        unpaid=sum(sum(p.get("remaining_resources", {}).values()) for p in projects),
        sites=sum(t.get("buildable", False) for t in obs.get("territory", ())),
        routes=sum(p.get("trade_allowed", False) for p in obs.get("trade_partners", ())),
        offers=len(trade.get("market_offers", ())), markets=len(markets),
        in_transit=trade.get("caravans_in_transit", 0), returning=trade.get("caravans_returning", 0),
        decrees=len(nation.get("active_decrees", ())), wars=len(nation.get("at_war_with", ())),
        missing=len(last.get("missing_needs", ())), gold_received=last.get("gold_received", 0),
    )
    ratios = dict(
        has_happiness=obs.get("happiness") is not None, happiness=(obs.get("happiness") or 0) / 100,
        satisfaction=last.get("satisfaction_percent", 0), tax=nation.get("tax_rate", 0),
        capital=nation.get("is_capital", False),
        occupancy=_ratio(inventory.get("stored_total", 0), counts["capacity"]),
        employment=_ratio(counts["employed"], counts["available"]),
        productivity=_ratio(fsum(b.get("location_productivity", 0) for b in buildings), len(buildings)),
    )
    needs = _materials(obs.get("needs_per_turn", {}))
    for resource, stock in _materials(inventory.get("stored", {})).items():
        need = needs[resource]
        counts[f"stock.{resource}"] = stock
        counts[f"need.{resource}"] = need
        ratios[f"short.{resource}"] = stock < need
        if detailed:
            ratios[f"coverage.{resource}"] = stock / need if need else 1.0
            counts[f"surplus.{resource}"] = max(0, stock - need)
    if detailed:
        offers = [o for m in markets for o in m.get("offers", {}).values()]
        counts.update(
            staffing_gap=sum(abs(b.get("current_workers", 0) - b.get("requested_workers", 0))
                             for b in buildings),
            max_workers=sum(b.get("max_workers", 0) for b in buildings),
            project_turns=sum(p.get("remaining_turns", 0) for p in projects),
            market_units=sum(o["units"] for o in offers),
            market_price=_ratio(sum(o["unit_price_limit"] for o in offers), len(offers)),
        )
        for field in ("caravan_slots", "offer_slots", "caravan_cargo", "open_offer_units"):
            counts[field] = (trade.get("limits") or {}).get(field, 0)
        for field in ("gold_income", "gold_tax"):
            counts[field] = (last.get("happiness") or {}).get(field, 0)
        for field in ("produced", "population_consumed", "production_consumed", "project_consumed",
                      "lost", "trade_reserved", "trade_received", "market_trade_units", "production_tax"):
            counts[field] = sum(last.get(field, {}).values())
        for field in ("market_trades", "caravans_dispatched", "unfunded_caravan_orders"):
            counts[field] = last.get(field, 0)
        for field in ("completed_projects", "failed_projects"):
            counts[field] = len(last.get(field, ()))
    return counts, ratios


def _nation(obs, detailed, last):
    towns = obs.get("settlements", ())
    decrees = obs.get("decrees", {})
    military = obs.get("military", {})
    taxes = last.get("taxes", {})
    upkeep = last.get("decree_upkeep", {})
    counts = dict(
        treasury=obs.get("treasury", 0), capital_loss=obs.get("capital_loss_turns", 0),
        capacity=obs.get("stock_capacity", 0), settlements=len(towns),
        population=sum(s.get("population", 0) for s in towns),
        others=len(obs.get("other_nations", ())), slots=decrees.get("slots", 0),
        used_slots=decrees.get("used_slots", 0), food_upkeep=military.get("food_upkeep", 0),
        gold_upkeep=military.get("gold_upkeep", 0), taxes=taxes.get("gold_received", 0),
        decree_cost=upkeep.get("gold_paid", 0),
    )
    ratios = dict(
        tax=obs.get("tax_rate", 0), weariness=obs.get("war_weariness", 0) / 255,
        occupancy=_ratio(obs.get("stock_total", 0), counts["capacity"]),
        attacked=_ratio(sum(s.get("under_attack", False) for s in towns), len(towns)),
    )
    for resource, stock in _materials(obs.get("stock", {})).items():
        counts[f"stock.{resource}"] = stock
    columns = ("population", "gold", "free_capacity")
    if detailed:
        columns += ("garrison", "conquest_turns")
        for field in ("relations", "warning_period", "incoming_proposals", "outgoing_proposals"):
            counts[field] = len(obs.get("diplomacy", {}).get(field, ()))
        armies = military.get("armies", ())
        counts.update(
            states=len(decrees.get("states", {})), armies=len(armies),
            recruitments=len(military.get("recruitments", ())),
            soldiers=sum(a["soldiers"] for a in armies),
            conscripts=sum(c["available"] for c in military.get("conscription", {}).values()),
            stock_received=sum(taxes.get("stock_received", {}).values()),
            stock_lost=sum(taxes.get("stock_lost", {}).values()),
            revoked=len(upkeep.get("revoked_unpaid", ())),
        )
    for field in columns:
        values = [s.get(field, 0) for s in towns]
        counts[f"{field}.min"] = min(values, default=0)
        counts[f"{field}.mean"] = _ratio(sum(values), len(values))
        counts[f"{field}.max"] = max(values, default=0)
    return counts, ratios


def features(role, observation: dict, detailed: bool) -> dict[str, float]:
    project = {"nation": _nation, "settlement": _settlement}[role]
    last = observation.get("last_turn")
    counts, ratios = project(observation, detailed, last or {})
    if detailed:
        counts["sightings"] = sum(len(t.get("troops", ())) for t in observation.get("troops", ()))
    ratios["has_last"] = last is not None
    values = {f"log.{name}": _scale(value) for name, value in counts.items()}
    values.update(ratios)
    if not all(map(isfinite, values.values())):
        raise ValueError("non-finite economic observation")
    return {name: max(0.0, min(1.0, float(v))) for name, v in values.items()}
