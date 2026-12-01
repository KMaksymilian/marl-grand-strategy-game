"""Deterministic settlement policies using the same action contract as models."""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any, Protocol


Observation = Mapping[str, Any]
Action = dict[str, Any]

_FIXED_PRICE = 2
_CARAVAN_BATCH = 1_000  # inventory units
_FIXED_TRADE_PERIOD = 4
_EXPLORATION_PERIOD = 3
_MAX_MARKET_AGE = 6
_MAX_BUY_PRICE = 4


class SettlementPolicy(Protocol):
    """Choose ordered commands from one settlement's local observation."""

    def actions(self, observation: Observation) -> list[Action]: ...


def _offer(material: str, side: str, units: int, price: int) -> Action:
    return {
        "resource": material,
        "side": side,
        "units": units,
        "price_per_unit": price,
    }


def _active_buildings(observation: Observation) -> list[Observation]:
    return sorted(
        (building for building in observation["buildings"] if building["active"]),
        key=lambda building: building["building_id"],
    )


def _recipes(observation: Observation) -> dict[str, Sequence[Observation]]:
    return {
        blueprint["building_type"]: blueprint["recipes"]
        for blueprint in observation["building_types"]
    }


def _worker_changes(
    targets: Sequence[tuple[Observation, int]],
) -> list[Action]:
    # Free workers before assigning them to another building.
    ordered = sorted(
        targets,
        key=lambda pair: pair[1] >= pair[0]["requested_workers"],
    )
    return [
        {
            "type": "set_building_workers",
            "building_id": building["building_id"],
            "workers": workers,
        }
        for building, workers in ordered
        if workers != building["requested_workers"]
    ]


def _recipe_change(building: Observation, recipe: Observation) -> list[Action]:
    recipe_id = recipe.get("id")
    if recipe_id is None or recipe_id == building.get("selected_recipe_id"):
        return []
    return [{
        "type": "set_building_recipe",
        "building_id": building["building_id"],
        "recipe_id": recipe_id,
    }]


def _sell_surplus(
    observation: Observation,
    retain: Mapping[str, int],
) -> list[Action]:
    trade = observation["trade"]
    limits = trade.get("limits", {})
    units_left = limits.get("open_offer_units", 2**32 - 1)
    slots = limits.get("offer_slots")
    stock = observation["inventory"]["stored"]
    surplus = sorted(
        ((units - retain.get(material, 0), material) for material, units in stock.items()),
        key=lambda item: (-item[0], item[1]),
    )
    if slots is not None:
        surplus = surplus[:slots]

    offers = []
    for available, material in surplus:
        units = min(available, units_left)
        if units <= 0:
            break
        offers.append(_offer(material, "sell", units, _FIXED_PRICE))
        units_left -= units

    if offers == trade["market_offers"]:
        return []
    if not offers:
        return [{"type": "clear_market_offers"}]
    return [{"type": "publish_market_offers", "offers": offers}]


def _trade_partners(observation: Observation) -> list[int]:
    return sorted(
        partner["settlement_id"]
        for partner in observation["trade_partners"]
        if partner["trade_allowed"]
    )


def _order_purchase(
    observation: Observation,
    partner: int,
    material: str,
    shortage: int,
    price: int,
) -> list[Action]:
    trade = observation["trade"]
    limits = trade.get("limits", {})
    # The baselines keep at most one outstanding order.
    if trade["caravans_in_transit"] or trade["caravans_returning"]:
        return []
    if limits.get("caravan_slots") == 0:
        return []

    inventory = observation["inventory"]
    free_storage = max(0, inventory["capacity"] - inventory["stored_total"])
    units = min(
        shortage,
        _CARAVAN_BATCH,
        limits.get("caravan_cargo", _CARAVAN_BATCH),
        free_storage,
        observation["gold"] // price,
    )
    if units <= 0:
        return []
    return [{
        "type": "order_caravan",
        "receiver_id": partner,
        "offers": [_offer(material, "buy", units, price)],
    }]


class FixedRulePolicy:
    """Staff existing buildings in ID order and schedule purchases every four turns."""

    def actions(self, observation: Observation) -> list[Action]:
        needs = observation["needs_per_turn"]
        stock = observation["inventory"]["stored"]
        retain = {material: 2 * units for material, units in needs.items()}
        recipes = _recipes(observation)
        workers_left = observation["workforce"]["available"]
        changes = []
        targets = []

        for building in _active_buildings(observation):
            options = recipes.get(building["building_type"], ())
            workers = min(workers_left, building["max_workers"])
            targets.append((building, workers))
            workers_left -= workers
            if options:
                # The first listed recipe is this baseline's fixed production plan.
                recipe = options[0]
                changes.extend(_recipe_change(building, recipe))
                for material, units in recipe["inputs"].items():
                    planned_input = units * workers // building["max_workers"] if workers else 0
                    retain[material] = retain.get(material, 0) + planned_input

        actions = _worker_changes(targets) + changes + _sell_surplus(observation, retain)
        partners = _trade_partners(observation)
        turn = observation["turn"]
        if partners and turn % _FIXED_TRADE_PERIOD == 0:
            shortages = [
                (demand - stock.get(material, 0), material)
                for material, demand in needs.items()
            ]
            deficit, material = max(shortages, default=(0, ""))
            if deficit > 0:
                index = turn // _FIXED_TRADE_PERIOD % len(partners)
                actions.extend(
                    _order_purchase(observation, partners[index], material, deficit, _FIXED_PRICE)
                )
        return actions


class ShortageAwarePolicy:
    """Prioritize understocked outputs and trade using observed foreign offers."""

    def actions(self, observation: Observation) -> list[Action]:
        needs = observation["needs_per_turn"]
        stock = observation["inventory"]["stored"]
        reserve = {material: 2 * quantity for material, quantity in needs.items()}
        target_stock = dict(reserve)
        recipes = _recipes(observation)
        buildings = _active_buildings(observation)
        for building in buildings:
            for recipe in recipes.get(building["building_type"], ()):
                for material, units in recipe["inputs"].items():
                    target_stock[material] = max(units, target_stock.get(material, 0))

        def pressure(recipe: Observation) -> Fraction:
            # One means a target material is entirely absent.
            return max(
                (
                    Fraction(
                        max(0, target_stock[material] - stock.get(material, 0)),
                        target_stock[material],
                    )
                    for material in recipe["outputs"]
                    if target_stock.get(material, 0) > 0
                ),
                default=Fraction(0),
            )

        plan = []
        passive = []
        for building in buildings:
            options = recipes.get(building["building_type"], ())
            if options:
                selected = building.get("selected_recipe_id")
                recipe = max(options, key=lambda recipe: (pressure(recipe), recipe.get("id") == selected))
                plan.append((building, recipe))
            else:
                passive.append(building)
        plan.sort(key=lambda pair: (-pressure(pair[1]), pair[0]["building_id"]))
        workers_left = observation["workforce"]["available"]
        inputs_remaining = {
            material: max(0, amount - needs.get(material, 0))
            for material, amount in stock.items()
        }
        targets = []
        changes = []
        for building, recipe in plan:
            capacity = building["max_workers"]
            workers = min(workers_left, capacity)
            for material, units in recipe["inputs"].items():
                if units > 0:
                    workers = min(workers, inputs_remaining.get(material, 0) * capacity // units)
            targets.append((building, workers))
            workers_left -= workers
            changes.extend(_recipe_change(building, recipe))
            for material, units in recipe["inputs"].items():
                if capacity > 0:
                    planned_input = units * workers // capacity
                    inputs_remaining[material] = inputs_remaining.get(material, 0) - planned_input
                    reserve[material] = reserve.get(material, 0) + planned_input

        # Preserve existing passive staffing as far as the remaining budget permits.
        for building in passive:
            workers = min(workers_left, building["requested_workers"])
            targets.append((building, workers))
            workers_left -= workers
        actions = _worker_changes(targets) + changes + _sell_surplus(observation, reserve)
        actions.extend(self._purchase(observation, target_stock))
        return actions

    @staticmethod
    def _purchase(observation: Observation, target_stock: Mapping[str, int]) -> list[Action]:
        stock = observation["inventory"]["stored"]
        partners = _trade_partners(observation)
        markets = {market["market"]: market for market in observation["trade"]["known_markets"]}
        turn = observation["turn"]
        shortages = {
            material: target - stock.get(material, 0)
            for material, target in target_stock.items()
            if target > stock.get(material, 0)
        }
        if not shortages or not partners:
            return []

        urgent = sorted(
            shortages,
            key=lambda material: (
                -Fraction(shortages[material], target_stock[material]),
                -shortages[material],
                material,
            ),
        )
        fresh = [
            markets[partner]
            for partner in partners
            if partner in markets and turn - markets[partner]["observed_turn"] <= _MAX_MARKET_AGE
        ]
        for material in urgent:
            candidates = []
            for market in fresh:
                offer = market["offers"].get(material)
                if offer and offer["side"] == "sell" and offer["units"] > 0:
                    # A zero-gold buy-only caravan cannot be funded by the engine.
                    price = max(1, offer["unit_price_limit"])
                    if price <= _MAX_BUY_PRICE:
                        candidates.append(
                            (price, -market["observed_turn"], market["market"], offer["units"])
                        )
            for price, _, partner, units in sorted(candidates):
                order = _order_purchase(
                    observation, partner, material, min(units, shortages[material]), price
                )
                if order:
                    return order

        # Retry unobserved or stale partners on a fixed cadence.
        if turn % _EXPLORATION_PERIOD != 0:
            return []
        fresh_partners = {market["market"] for market in fresh}
        exploration = [partner for partner in partners if partner not in fresh_partners]
        if not exploration:
            return []
        material = urgent[0]
        partner = exploration[turn // _EXPLORATION_PERIOD % len(exploration)]
        return _order_purchase(observation, partner, material, shortages[material], _FIXED_PRICE)
