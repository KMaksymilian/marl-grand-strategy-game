"""Semantic H/B/D and candidate channels. No mutable packet or world references."""

import json

from ml_brain.encoding.rl.numeric import ACTION_TYPES, _QUANTITIES, _scale, model_value
from ml_brain.policies.profiles import STORAGE_DESCRIPTIONS
from ml_brain.policies.sequential import DecisionState
from ml_brain.encoding.economic_features import RESOURCES

PARAMETERS = tuple("""
type building_type site settlement_id gold rate_bits rate_percent amount units workers
price_per_unit productivity_percent receiver_id resource side more unit_index building_id
recipe_id project_id army_id into province_id target unit decree treaty proposer accept storage_strategy
""".split())

# Frozen vocabularies from the bundled catalogues. Unknown mod content is explicit.
RESOURCE = tuple(key.lower() for key in RESOURCES) + ("food", "labour")
BUILDING = """plantation ranch waterfront date_dryer logging_camp quarry clay_pit limestone_quarry
mine_coal mine_iron_ore mine_copper_ore mine_tin_ore charcoal_kiln bakery slaughterhouse smokehouse
date_press sawmill stonemason brickworks steelworks bronze_smelter brewery carpentry builder
blacksmith foundry warehouse market monument wall_1 wall_2 wall_3""".split()
VOCAB = {
    "storage_strategy": tuple(STORAGE_DESCRIPTIONS),
    "type": ACTION_TYPES, "building_type": BUILDING, "resource": RESOURCE,
    "side": ("buy", "sell"), "more": ("add", "done"), "accept": ("true", "false"),
    "treaty": ("trade_agreement", "alliance", "peace"),
    "unit": ("levy", "spearmen", "archers", "cavalry", "siege_engines"),
    "decree": """agricultural_decree craft_reform state_mining great_construction free_trade
    protectionism military_levy mobilization discipline food_rationing games art_patronage
    national_fortification""".split(),
}


def _code(vocab, value):
    if value is None:
        return 0
    key = str(value).lower()
    if vocab is RESOURCE:
        key = key.replace("_", "")
    return vocab.index(key) + 1 if key in vocab else len(vocab) + 1


def _bits(out, name, code, width):
    for i in range(width):
        out[f"{name}.{i}"] = float((code >> i) & 1)


def _number(parameter, raw):
    if parameter not in _QUANTITIES:
        return 0.
    value = model_value(parameter, raw)
    if parameter == "rate_bits":
        return float(value)
    if parameter.endswith("_percent"):
        return value / 100
    return _scale(value)


def _row(obs, table, column, value):
    if value is not None:
        for item in obs.get(table, ()):
            if item.get(column) == value:
                return item
    return {}


def _context(obs, pending, detailed):
    resource = pending.get("resource")
    stock = obs.get("stock", obs.get("inventory", {}).get("stored", {}))
    needs = obs.get("needs_per_turn", {})
    target = _row(obs, "settlements", "settlement_id", pending.get("settlement_id"))
    building = _row(obs, "buildings", "building_id", pending.get("building_id"))
    kind = pending.get("building_type", building.get("building_type"))
    blueprint = _row(obs, "building_types", "building_type", kind)
    territory = obs.get("territory", ())
    site = pending.get("site", -1)
    tile = territory[site] if 0 <= site < len(territory) else {}
    out = {
        "resource.known": float(resource in stock or resource in needs),
        "resource.stock": _scale(stock.get(resource, 0)),
        "resource.need": _scale(needs.get(resource, 0)),
        "resource.short": float(stock.get(resource, 0) < needs.get(resource, 0)),
        "target.visible": float(bool(target)),
        "target.population": _scale(target.get("population", 0)),
        "target.gold": _scale(target.get("gold", 0)),
        "target.space": _scale(target.get("free_capacity", 0)),
        "building.workers": _scale(building.get("requested_workers", 0)),
        "building.limit": _scale(building.get("max_workers", blueprint.get("max_workers", 0))),
        "site.coastal": float(tile.get("coastal", False)),
        "offer.units": _scale(pending.get("units", 0)),
    }
    _bits(out, "resource.kind", _code(RESOURCE, resource), 5)
    _bits(out, "building.kind", _code(BUILDING, kind), 6)
    _bits(out, "offer.side", _code(VOCAB["side"], pending.get("side")), 2)
    if detailed:
        cost = blueprint.get("construction_resources") or {}
        recipe = _row(blueprint, "recipes", "id", pending.get("recipe_id"))
        market = _row(obs.get("trade", {}), "known_markets", "market", pending.get("receiver_id"))
        offer = market.get("offers", {}).get(resource, {})
        out.update({
            "market.visible": float(bool(market)),
            "market.offer": float(bool(offer)),
            "market.price": _scale(offer.get("unit_price_limit", 0)),
            "market.units": _scale(offer.get("units", 0)),
            "recipe.current": float(bool(recipe) and recipe["id"] == building.get("selected_recipe_id")),
            "recipe.short": float(any(stock.get(k, 0) < v for k, v in recipe.get("inputs", {}).items())),
            "recipe.needed": float(any(stock.get(k, 0) < needs.get(k, 0) for k in recipe.get("outputs", {}))),
            "target.attacked": float(target.get("under_attack", False)),
            "target.garrison": _scale(target.get("garrison", 0)),
            "building.turns": _scale(blueprint.get("construction_turns", 0)),
            "building.tier": _scale(blueprint.get("tier", 0)),
            "building.cost_visible": float(bool(cost)),
            "building.material_short": float(any(stock.get(k, 0) < v for k, v in cost.items())),
            "site.buildable": float(tile.get("buildable", False)),
            "subsidy.gold": _scale(pending.get("gold", 0)),
        })
    return out


def _pending(state):
    pending = {}
    if state.head.stage.parameter != "type":
        for choice in reversed(state.history):
            name = choice.head.stage.parameter
            if name == "more":
                # Keep fixed fields of a compound command, drop the previous item's fields.
                for key in ("units", "resource", "side", "price_per_unit"):
                    pending.setdefault(key, None)
            else:
                pending.setdefault(name, choice.value)
            if name == "type":
                break
    if "opportunity" in pending:
        receiver, resource, side = json.loads(pending.pop("opportunity"))
        pending["receiver_id"] = receiver
        pending.setdefault("resource", resource)
        pending.setdefault("side", side)
    return {k: v for k, v in pending.items() if v is not None}


def _stage(state, command):
    out = {}
    _bits(out, "command", _code(ACTION_TYPES, command), 5)
    _bits(out, "parameter", _code(PARAMETERS, state.head.stage.parameter), 5)
    return out


def action(state: DecisionState, observation: dict, detailed: bool, index: int):
    """The sparse index determines the exact value. Feature equality need not imply identity."""
    stage = state.head.stage
    local = state.head.local_index(index)
    raw = stage.options[local]
    name = stage.parameter
    pending = _pending(state)
    pending[name] = raw
    out = _stage(state, pending.get("type"))
    out.update(_context(observation, pending, detailed))
    out["resource.available"] = _scale(dict(state.available_stock).get(pending.get("resource"), 0))
    out["stop"] = float(name == "type" and raw == "stop")
    out["value"] = _number(name, raw)
    out["rank"] = local / max(1, len(stage.options) - 1) if name in _QUANTITIES else 0.
    out["zero"] = float(name in _QUANTITIES and out["value"] == 0.)
    _bits(out, "category", _code(VOCAB[name], raw) if name in VOCAB else 0, 6)
    return out


def _history(state, detailed):
    # Four ordinary command slots. Additional commands and variable item lists
    # feed the same ordered recurrence, with an explicit overflow signal.
    slots = 4 if detailed else 2
    rows = [[0.] * 11 for _ in range(slots)]
    slot = -1
    for selection in state.history:
        head = selection.head
        name = head.stage.parameter
        value = selection.value
        if name == "type" or slot < 0:
            slot += 1
        row = rows[min(slots - 1, slot)]
        if name == "type":
            code = _code(ACTION_TYPES, value)
            for i in range(5):
                row[i] = (row[i] + ((code >> i) & 1)) / 2
        else:
            row[5] = (row[5] + _code(PARAMETERS, name) / (len(PARAMETERS) + 1)) / 2
            if name in VOCAB:
                row[6] = (row[6] + _code(VOCAB[name], value) / (len(VOCAB[name]) + 1)) / 2
            elif name in _QUANTITIES:
                row[10] = _number(name, head.stage.options[head.local_index(selection.index)])
                row[7] = (row[7] + row[10]) / 2
            else:
                # Local identity only, independent of raw ID magnitude.
                row[8] = (row[8] + (head.local_index(selection.index) + 1) / len(head.stage.options)) / 2
        row[9] = (row[9] + float(len(head.stage.options) == 1)) / 2
    labels = ("type0", "type1", "type2", "type3", "type4", "field", "category", "quantity", "local", "singleton", "last_quantity")
    out = {f"history.{i}.{key}": v for i, row in enumerate(rows) for key, v in zip(labels, row)}
    out["history.overflow"] = float(slot >= slots)
    out["history.length"] = _scale(len(state.history))
    return out


def features(state: DecisionState, observation: dict, detailed: bool):
    pending = _pending(state)
    stage = state.head.stage
    out = _history(state, detailed)
    out.update(_stage(state, pending.get("type")))
    out.update(_context(observation, pending, detailed))
    out["resource.available"] = _scale(dict(state.available_stock).get(pending.get("resource"), 0))
    out.update({
        "budget.known": float(state.available_gold is not None),
        "budget.gold": _scale(state.available_gold or 0),
        "budget.reserved_gold": _scale(max(0, observation.get("treasury", 0) - state.available_gold)
                                       if state.available_gold is not None else 0),
        "budget.stock": _scale(min(2**64 - 1, sum(v for _, v in state.available_stock))),
        "domain.raw_singleton": float((state.raw_count or len(stage.options)) == 1),
        "domain.profile_singleton": float((state.policy_count or len(stage.options)) == 1),
        "domain.restricted": float((state.raw_count or len(stage.options)) > len(stage.options)),
        "commands.left": _scale(state.remaining_commands),
        "commands.completed": _scale(len(state.commands)),
        "turns.known": float(state.remaining_turns is not None),
        "turns.left": _scale(state.remaining_turns or 0),
        "domain.size": _scale(len(stage.options)),
        "domain.singleton": float(len(stage.options) == 1),
        "domain.first": _number(stage.parameter, stage.options[0]),
        "domain.last": _number(stage.parameter, stage.options[-1]),
    })
    return out
