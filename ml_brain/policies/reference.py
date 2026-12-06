"""Deterministic references for nations and settlements."""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from ..contracts import (
    Action, DecisionContext, JsonObject, NationChoice, NationObservation, SettlementChoice,
    SettlementObservation,
)

_TARGET_SETTLEMENT_GOLD = 3
_FIXED_PRICE = 2
_CARAVAN_BATCH = 1_000  # inventory units
_EXPLORATION_PERIOD = 3
_MAX_MARKET_AGE = 6
_MAX_BUY_PRICE = 4


class ReferenceNationAgent:
    """Top up the poorest owned settlement, breaking ties by settlement ID."""

    def decide(self, observation: NationObservation, context: DecisionContext) -> NationChoice:
        """Subsidize the poorest settlement up to the gold target when the treasury can cover it."""
        if "subsidize" not in context.allowed_action_types:
            return {"kind": "abstain"}

        poorest = min(
            observation["settlements"],
            key=lambda settlement: (settlement["gold"], settlement["settlement_id"]),
            default=None,
        )
        if poorest is None:
            return {"kind": "abstain"}
        grant = _TARGET_SETTLEMENT_GOLD - poorest["gold"]
        if not 0 < grant <= observation["treasury"]:
            return {"kind": "abstain"}

        return {"kind": "actions", "actions": [{
            "type": "subsidize", "settlement_id": poorest["settlement_id"],
            "gold": grant, "resources": {},
        }]}


class ReferenceSettlementAgent:
    """Prioritize understocked outputs and trade using observed foreign offers."""

    def decide(
        self, observation: SettlementObservation, context: DecisionContext,
    ) -> SettlementChoice:
        """Choose staffing and trade actions for shortages, keeping only actions allowed this turn."""
        actions = [
            action for action in _shortage_aware_actions(observation)
            if action["type"] in context.allowed_action_types
        ]
        if not actions:
            return {"kind": "abstain"}
        return {"kind": "actions", "actions": actions}


def _offer(material: str, side: str, units: int, price: int) -> Action:
    """Build a market offer with the specified quantity and price per unit."""
    return {
        "resource": material,
        "side": side,
        "units": units,
        "price_per_unit": price,
    }


def _active_buildings(observation: SettlementObservation) -> list[JsonObject]:
    """List active buildings in ID order so planning ties are resolved deterministically."""
    return sorted(
        (building for building in observation["buildings"] if building["active"]),
        key=lambda building: building["building_id"],
    )


def _recipes(observation: SettlementObservation) -> dict[str, Sequence[JsonObject]]:
    """Index the recipes in the observation by building type."""
    return {
        blueprint["building_type"]: blueprint["recipes"]
        for blueprint in observation["building_types"]
    }


def _worker_changes(
    targets: Sequence[tuple[JsonObject, int]],
) -> list[Action]:
    """Emit changed staffing targets, releasing workers before assigning them elsewhere."""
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


def _recipe_change(building: JsonObject, recipe: JsonObject) -> list[Action]:
    """Emit a recipe change only when the proposed recipe has a different, usable ID."""
    recipe_id = recipe.get("id")
    if recipe_id is None or recipe_id == building.get("selected_recipe_id"):
        return []
    return [{
        "type": "set_building_recipe",
        "building_id": building["building_id"],
        "recipe_id": recipe_id,
    }]


def _sell_surplus(
    observation: SettlementObservation,
    retain: Mapping[str, int],
) -> list[Action]:
    """Offer stock above the reserve within market limits and clear outdated offers when needed."""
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


def _trade_partners(observation: SettlementObservation) -> list[int]:
    """List settlement IDs with trade permission in ascending order."""
    return sorted(
        partner["settlement_id"]
        for partner in observation["trade_partners"]
        if partner["trade_allowed"]
    )


def _order_purchase(
    observation: SettlementObservation,
    partner: int,
    material: str,
    shortage: int,
    price: int,
) -> list[Action]:
    """Create one purchase order sized by shortage, cargo capacity, free storage, and available gold."""
    trade = observation["trade"]
    limits = trade.get("limits", {})
    # Keep at most one outstanding order.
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


def _shortage_aware_actions(observation: SettlementObservation) -> list[Action]:
    """Plan staffing for scarce outputs, then sell surplus stock and buy materials below target."""
    needs = observation["needs_per_turn"]
    stock = observation["inventory"]["stored"]
    reserve = {material: 2 * quantity for material, quantity in needs.items()}
    recipes = _recipes(observation)
    buildings = _active_buildings(observation)
    target_stock = _stock_targets(reserve, recipes, buildings)
    plan, passive = _production_plan(buildings, recipes, target_stock, stock)
    actions = _staff_buildings(observation, plan, passive, reserve)
    actions.extend(_sell_surplus(observation, reserve))
    actions.extend(_purchase(observation, target_stock))
    return actions


def _stock_targets(
    reserve: Mapping[str, int],
    recipes: Mapping[str, Sequence[JsonObject]],
    buildings: Sequence[JsonObject],
) -> dict[str, int]:
    """Set each stock target to the greater of its needs reserve and any single recipe's input demand."""
    target_stock = dict(reserve)
    for building in buildings:
        for recipe in recipes.get(building["building_type"], ()):
            for material, units in recipe["inputs"].items():
                target_stock[material] = max(units, target_stock.get(material, 0))
    return target_stock


def _production_plan(
    buildings: Sequence[JsonObject],
    recipes: Mapping[str, Sequence[JsonObject]],
    target_stock: Mapping[str, int],
    stock: Mapping[str, int],
) -> tuple[list[tuple[JsonObject, JsonObject]], list[JsonObject]]:
    """Choose recipes by output shortage fraction, then rank buildings by that fraction and ID."""

    def pressure(recipe: JsonObject) -> Fraction:
        """Return the largest fraction of any target output missing from stock, where one means absent."""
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
    return plan, passive


def _staff_buildings(
    observation: SettlementObservation,
    plan: Sequence[tuple[JsonObject, JsonObject]],
    passive: Sequence[JsonObject],
    reserve: dict[str, int],
) -> list[Action]:
    """Assign available workers within recipe input limits and add their planned inputs to the reserve."""
    needs = observation["needs_per_turn"]
    stock = observation["inventory"]["stored"]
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
    return _worker_changes(targets) + changes


def _purchase(observation: SettlementObservation, target_stock: Mapping[str, int]) -> list[Action]:
    """Buy the most urgent affordable shortage from fresh offers or explore stale partners on schedule."""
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
    order = _purchase_from_offers(observation, fresh, urgent, shortages)
    if order:
        return order
    return _explore_market(observation, partners, fresh, urgent[0], shortages[urgent[0]])


def _purchase_from_offers(
    observation: SettlementObservation,
    fresh: Sequence[JsonObject],
    urgent: Sequence[str],
    shortages: Mapping[str, int],
) -> list[Action]:
    """Try shortages in urgency order and prefer cheaper, newer offers before breaking ties by market ID."""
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
    return []


def _explore_market(
    observation: SettlementObservation,
    partners: Sequence[int],
    fresh: Sequence[JsonObject],
    material: str,
    shortage: int,
) -> list[Action]:
    """On exploration turns, rotate through partners whose offers are stale or unknown and try a fixed-price order."""
    turn = observation["turn"]
    if turn % _EXPLORATION_PERIOD != 0:
        return []
    fresh_partners = {market["market"] for market in fresh}
    exploration = [partner for partner in partners if partner not in fresh_partners]
    if not exploration:
        return []
    partner = exploration[turn // _EXPLORATION_PERIOD % len(exploration)]
    return _order_purchase(observation, partner, material, shortage, _FIXED_PRICE)
