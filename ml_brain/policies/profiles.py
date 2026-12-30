"""Actor-local priorities over the material and site IDs supplied by V3."""

from collections import Counter
from collections.abc import Iterable
from itertools import zip_longest

from ml_brain.connection.contracts import SettlementObservation


# Append only. The order defines the storage head even when two orders coincide.
STORAGE_DESCRIPTIONS = {
    "default": "Use catalog order",
    "food_first": "Store raw and processed foods first",
    "population_first": "Largest resident needs per turn first",
    "construction_first": "Outstanding project costs, then common building materials",
    "industry_first": "Active recipe inputs, then common production inputs",
    "military_first": "Fortifications, then equipment materials",
    "scarcity_first": "Largest shortfall for residents and ongoing projects first",
    "balanced": "Alternate resident needs, construction and production inputs",
}

# V3 supplies IDs but no category or unit catalog. These static preferences
# only partition the observed list. New IDs still participate in every order.
_FOOD = {"Grain", "Cattle", "Fish", "Dates", "Bread", "Meat", "SmokedFish", "DateSyrup"}
_EQUIPMENT = {"Bronze", "Planks", "Tools", "Cattle", "Steel"}


def storage_orders(
    observation: SettlementObservation, resources: Iterable[str],
) -> dict[str, tuple[str, ...]]:
    """Resolve profiles once at selection time. Stable sorts break ties by catalog order."""
    catalog = tuple(dict.fromkeys(r for r in resources if r != "Labour"))
    stock = observation.get("inventory", {}).get("stored", {})
    needs = observation.get("needs_per_turn", {})
    outstanding = Counter()
    for project in observation.get("projects", ()):
        outstanding.update(project["remaining_resources"])

    construction = Counter()
    industry = Counter()
    recipes = {}
    for blueprint in observation.get("building_types", ()):
        construction.update(blueprint.get("construction_resources", {}).keys())
        recipes[blueprint["building_type"]] = blueprint.get("recipes", ())
        for recipe in blueprint.get("recipes", ()):
            industry.update(recipe.get("inputs", {}).keys())
    active = Counter()
    for building in observation.get("buildings", ()):
        if not building.get("active"):
            continue
        available = recipes.get(building["building_type"], ())
        for recipe in available:
            if len(available) == 1 or recipe.get("id") == building.get("selected_recipe_id"):
                active.update(recipe.get("inputs", {}))

    def priority(score):
        return tuple(sorted(catalog, key=score, reverse=True))

    population = priority(lambda r: needs.get(r, 0))
    projects = priority(lambda r: (outstanding[r], construction[r]))
    production = priority(lambda r: (active[r], industry[r]))
    groups = zip_longest(
        (r for r in population if needs.get(r, 0)),
        (r for r in projects if outstanding[r] or construction[r]),
        (r for r in production if active[r] or industry[r]),
    )
    alternating = [r for group in groups for r in group if r is not None]
    return {
        "default": catalog,
        "food_first": priority(_FOOD.__contains__),
        "population_first": population,
        "construction_first": projects,
        "industry_first": production,
        "military_first": priority(lambda r: (r == "FortificationComponents", r in _EQUIPMENT)),
        "scarcity_first": priority(lambda r: max(0, needs.get(r, 0) + outstanding[r] - stock.get(r, 0))),
        "balanced": tuple(dict.fromkeys((*alternating, *catalog))),
    }


# Biome::determine in core/src/world/terrain/biome.rs. V3 exposes these two
# terrain labels, and the efficiencies themselves come from the blueprint.
_MOISTURE = ("dry", "normal", "humid", "wet")
_BIOMES = {
    "lowland": dict(zip(_MOISTURE, ("desert", "grassland", "forest", "rainforest"))),
    "plains": dict(zip(_MOISTURE, ("desert", "grassland", "forest", "forest"))),
    "highland": dict(zip(_MOISTURE, ("hills", "hills", "taiga", "taiga"))),
    "mountain": dict(zip(_MOISTURE, ("tundra", "tundra", "snow", "snow"))),
}


def rank_sites(
    observation: SettlementObservation, building_type: str, sites: Iterable[int], k: int | None,
) -> tuple[int, ...]:
    """Rank legal sites by base biome efficiency. V3 has no travel yield for vacant sites."""
    if k is None:
        return tuple(sites)
    if type(k) is not int or k < 1:
        raise ValueError("top_k must be positive or null")
    blueprint = next((b for b in observation["building_types"] if b["building_type"] == building_type), {})
    efficiencies = blueprint.get("biome_efficiencies") or {}

    def key(site):
        tile = observation["territory"][site]
        biome = _BIOMES.get(tile.get("elevation"), {}).get(tile.get("moisture"))
        return -efficiencies.get(biome, 0), site

    return tuple(sorted(sites, key=key)[:k])
