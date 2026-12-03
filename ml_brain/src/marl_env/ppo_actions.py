"""Versioned categorical choices for the unmasked IPPO pilot.

Every settlement command has a slot. Each slot sends one command with bounded
parameters derived from local observations. Only the explicit no-op is empty.
The engine decides whether an emitted command is legal.
"""

from collections.abc import Mapping, Sequence
from typing import Any


ACTION_ENCODING_VERSION = 1
ACTION_NAMES = (
    "no_op",
    "construct_needed_good_first_site",
    "construct_logging_camp_last_site",
    "upgrade_first_building",
    "cancel_first_project",
    "staff_first_building_zero",
    "staff_first_building_half",
    "staff_first_building_full",
    "staff_last_building_full",
    "storage_order_needs_first",
    "storage_order_reversed",
    "publish_surplus_small",
    "publish_surplus_large",
    "publish_deficit_buy",
    "clear_market_offers",
    "caravan_buy_deficit_small",
    "caravan_buy_deficit_large",
    "caravan_buy_deficit_last_partner",
    "caravan_sell_surplus",
    "demolish_last_building",
    "recipe_first",
    "recipe_last",
)

_UNAVAILABLE_ID = 2**32 - 1
_MISSING_BLUEPRINT = "unavailable"
_MISSING_RECIPE = "unavailable"
_MISSING_POSITION = {"x": -1, "y": -1}

Observation = Mapping[str, Any]
Action = dict[str, Any]


def _choose(
    items: Sequence[Observation],
    field: str,
    *,
    last: bool = False,
) -> Observation:
    if not items:
        return {}
    return (max if last else min)(items, key=lambda item: item[field])


def _stock_and_needs(observation: Observation) -> tuple[Mapping[str, int], Mapping[str, int]]:
    return observation["inventory"]["stored"], observation["needs_per_turn"]


def _material(observation: Observation, side: str) -> str:
    stock, needs = _stock_and_needs(observation)
    if side == "buy" and needs:
        return max(sorted(needs), key=lambda material: needs[material] - stock.get(material, 0))
    if side == "sell" and stock:
        return max(sorted(stock), key=lambda material: stock[material] - needs.get(material, 0))
    storage_order = observation["inventory"]["storage_order"]
    return storage_order[0] if storage_order else "Wood"


def _offer(observation: Observation, side: str, units: int, price: int) -> Action:
    return {
        "resource": _material(observation, side),
        "side": side,
        "units": units,
        "price_per_unit": price,
    }


def _position(observation: Observation, last: bool) -> dict[str, int]:
    territory = observation["territory"]
    if not territory:
        return dict(_MISSING_POSITION)
    # Prefer visible sites, but use an occupied site when there are no open
    # sites. The command still goes to Rust to check the selected blueprint.
    ordered = sorted(
        territory,
        key=lambda tile: (
            not tile["buildable"],
            -tile["position"]["y"] if last else tile["position"]["y"],
            -tile["position"]["x"] if last else tile["position"]["x"],
        ),
    )
    return dict(ordered[0]["position"])


def _production_blueprint(observation: Observation) -> str:
    material = _material(observation, "buy")
    producers = [
        blueprint
        for blueprint in observation["building_types"]
        if any(material in recipe["outputs"] for recipe in blueprint["recipes"])
    ]
    return _choose(
        producers or observation["building_types"], "building_type"
    ).get("building_type", _MISSING_BLUEPRINT)


def _upgrade_blueprint(observation: Observation, building: Observation) -> str:
    catalog = observation["building_types"]
    current = next(
        (entry for entry in catalog if entry["building_type"] == building.get("building_type")),
        {},
    )
    current_recipes = current.get("recipes", ())
    variant_prefix = f"{current.get('building_type')}_"
    # A passive building has no output data to rank, so prefer a named variant
    # when one exists. Rust still checks whether this upgrade can be applied.
    candidates = [
        entry
        for entry in catalog
        if entry["tier"] == current.get("tier", 0) + 1
        and (
            entry["building_type"].startswith(variant_prefix)
            or any(
                previous["outputs"].keys() & next_recipe["outputs"].keys()
                for previous in current_recipes
                for next_recipe in entry["recipes"]
            )
        )
    ]
    return _choose(candidates, "building_type").get("building_type", _MISSING_BLUEPRINT)


def _recipe_id(observation: Observation, building: Observation, last: bool) -> str:
    blueprint = next(
        (
            entry
            for entry in observation["building_types"]
            if entry["building_type"] == building.get("building_type")
        ),
        {},
    )
    recipes = sorted(recipe["id"] for recipe in blueprint.get("recipes", ()) if "id" in recipe)
    return recipes[-1 if last else 0] if recipes else _MISSING_RECIPE


def decode_action(index: int, observation: Observation) -> list[Action]:
    """Translate a fixed policy index to a raw action batch for one settlement."""
    if type(index) is not int or not 0 <= index < len(ACTION_NAMES):
        raise ValueError(f"invalid pilot action index: {index!r}")
    choice = ACTION_NAMES[index]
    if choice == "no_op":
        return []
    if choice.startswith("construct_"):
        logging = choice == "construct_logging_camp_last_site"
        return [{
            "type": "construct",
            "building_type": "logging_camp" if logging else _production_blueprint(observation),
            "position": _position(observation, last=logging),
        }]
    if choice == "cancel_first_project":
        project = _choose(observation["projects"], "project_id")
        return [{"type": "cancel_project", "project_id": project.get("project_id", _UNAVAILABLE_ID)}]
    if choice.startswith("storage_order_"):
        order = observation["inventory"]["storage_order"]
        if choice == "storage_order_needs_first":
            needs = observation["needs_per_turn"]
            order = sorted(order, key=lambda material: (-needs.get(material, 0), material))
        else:
            order = list(reversed(order))
        return [{"type": "set_storage_order", "order": order}]
    if choice.startswith("publish_"):
        side, units, price = {
            "publish_surplus_small": ("sell", 100, 1),
            "publish_surplus_large": ("sell", 1_000, 2),
            "publish_deficit_buy": ("buy", 1_000, 2),
        }[choice]
        return [{"type": "publish_market_offers", "offers": [_offer(observation, side, units, price)]}]
    if choice == "clear_market_offers":
        return [{"type": choice}]
    if choice.startswith("caravan_"):
        side, units, price, last = {
            "caravan_buy_deficit_small": ("buy", 100, 2, False),
            "caravan_buy_deficit_large": ("buy", 1_000, 4, False),
            "caravan_buy_deficit_last_partner": ("buy", 1_000, 2, True),
            "caravan_sell_surplus": ("sell", 1_000, 2, False),
        }[choice]
        # A visible partner under an embargo remains a candidate.
        partner = _choose(observation["trade_partners"], "settlement_id", last=last)
        return [{
            "type": "order_caravan",
            "receiver_id": partner.get("settlement_id", observation["settlement_id"]),
            "offers": [_offer(observation, side, units, price)],
        }]

    last = choice in {"demolish_last_building", "staff_last_building_full"}
    building = _choose(observation["buildings"], "building_id", last=last)
    building_id = building.get("building_id", _UNAVAILABLE_ID)
    if choice == "upgrade_first_building":
        return [{
            "type": "upgrade",
            "building_id": building_id,
            "building_type": _upgrade_blueprint(observation, building),
        }]
    if choice.startswith("staff_"):
        capacity = building.get("max_workers", 0)
        workers = {"zero": 0, "half": capacity // 2, "full": capacity}[choice.rsplit("_", 1)[1]]
        return [{"type": "set_building_workers", "building_id": building_id, "workers": workers}]
    if choice == "demolish_last_building":
        return [{"type": "demolish", "building_id": building_id}]
    return [{
        "type": "set_building_recipe",
        "building_id": building_id,
        "recipe_id": _recipe_id(observation, building, last=choice == "recipe_last"),
    }]
