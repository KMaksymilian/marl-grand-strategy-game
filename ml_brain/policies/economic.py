"""Deterministic, local-observation bootstrap policy and guarded candidate profile.

The Rust engine remains authoritative. Preferences below are policy choices, not
new legality or production rules. Every emitted settlement command traverses V3.
"""
from math import ceil
from statistics import fmean

from .candidates import CandidatePacket
from .plans import _combine, plans as faction_v2

PROFILE = "faction-economy-v1"
CHAIN = ("logging_camp", "plantation", "sawmill", "quarry", "stonemason", "bakery")


def _site(observation, kind, options):
    tiles = observation["territory"]
    land = [t["position"] for t in tiles if t["buildable"]]
    cx, cy = (fmean(p[k] for p in land) for k in ("x", "y"))

    def rank(site):
        tile = tiles[site]
        e, m = tile["elevation"], tile["moisture"]
        x, y = tile["position"]["x"], tile["position"]["y"]
        if kind == "logging_camp":
            bonus = 4 if m in ("humid", "wet") else 0
        elif kind == "plantation":
            bonus = 5 if e in ("lowland", "plains") and m == "normal" else 2 if m == "humid" else 0
        elif kind == "quarry":
            bonus = 4 if e in ("highland", "mountain") else 0
        else:
            bonus = 0
        return bonus - abs(x-cx) - abs(y-cy), -site
    return max(options, key=rank)


def _staff(observation):
    """Prioritize ongoing wood and food; stop intermediate production at reserve."""
    stock, needs = observation["inventory"]["stored"], observation["needs_per_turn"]
    buildings = observation["buildings"]
    types = {b["building_type"]: b for b in observation["building_types"]}
    target = {b["building_id"]: 0 for b in buildings}
    remaining = observation["workforce"]["available"]
    built = {b["building_type"] for b in buildings}
    queued = {p["target"].get("building_type") for p in observation["projects"]}
    pending = built | queued
    wood = needs.get("Wood", 0)
    bread = needs.get("Bread", 0)
    # The prefix is deliberately staged: planks before stone bricks, then bread.
    desired = {
        "Wood": max(wood*2, 3000 if "bakery" not in built else wood*2),
        "Grain": max(bread*2, 2500) if stock.get("Grain", 0) < 12000 else bread*2,
        "Planks": 3000 if "bakery" not in pending and stock.get("Planks", 0) < 4000 else 0,
        "Stone": 2000 if "bakery" not in pending and stock.get("Stone", 0) < 5000 else 0,
        "StoneBricks": 2000 if "bakery" not in pending and stock.get("StoneBricks", 0) < 2000 else 0,
        "Bread": max(bread*2, 1500),
    }
    if stock.get("Bread", 0) > bread * 10:
        desired["Bread"] = bread
    if stock.get("Wood", 0) > wood * 10 + 10000:
        desired["Wood"] = wood
    if "bakery" not in built:
        desired["Wood"] = max(desired["Wood"], 4500)
    # During bootstrap, do not squander labour on stockpiling grain while bread is still on hand.
    if "bakery" not in pending and stock.get("Grain", 0) > 4000:
        desired["Grain"] = 0
    order = {k: i for i, k in enumerate(("logging_camp", "bakery", "plantation", "sawmill", "stonemason", "quarry"))}
    # Convert desired flow into workers using observed location productivity and recipe quantities.
    for b in sorted(buildings, key=lambda b: (order.get(b["building_type"], 99), b["building_id"])):
        recipes = types[b["building_type"]]["recipes"]
        recipe = next((r for r in recipes if r["id"] == b.get("selected_recipe_id")), None)
        if not recipe or not b["active"]:
            continue
        workers = max((ceil(desired.get(g, 0) * b["max_workers"] / max(1, amount * b["location_productivity"]))
                       for g, amount in recipe["outputs"].items()), default=0)
        for g, amount in recipe["inputs"].items():
            if amount:
                workers = min(workers, max(0, stock.get(g, 0)-needs.get(g, 0)) * b["max_workers"] // amount)
        workers = min(workers, b["max_workers"], remaining)
        target[b["building_id"]] = workers
        remaining -= workers
    changes = [(b, target[b["building_id"]]) for b in buildings if b["requested_workers"] != target[b["building_id"]]]
    return sorted(changes, key=lambda bw: (bw[1] >= bw[0]["requested_workers"], bw[0]["building_id"]))


def economic_packet(observation, context):
    """Use at most five V3 commands; no construction is immediately cancelled."""
    packet = CandidatePacket(observation, context)
    if context.role != "settlement":
        return ()
    for b, workers in _staff(observation):
        if packet.stage is None or "set_building_workers" not in packet.stage.options:
            break
        packet.append(dict(type="set_building_workers", building_id=b["building_id"], workers=workers))
    occupied = {b["building_type"] for b in observation["buildings"]} | {
        p["target"].get("building_type") for p in observation["projects"]}
    stock = observation["inventory"]["stored"].copy()
    blueprints = {b["building_type"]: b for b in observation["building_types"]}
    for kind in CHAIN:
        if packet.stage is None or "construct" not in packet.stage.options:
            break
        if kind in occupied or kind not in blueprints:
            continue
        if kind not in {g["building_type"] for g in context.candidates["construct"]}:
            continue
        if kind == "quarry" and stock.get("Stone", 0) >= 5000:
            continue
        costs = blueprints[kind]["construction_resources"]
        if any(stock.get(g, 0) < units for g, units in costs.items()):
            continue
        packet.choose("construct")
        if kind not in packet.stage.options:
            # A previous build may have reserved this type's only legal tile.
            # choice() emits the already completed prefix only.
            break
        packet.choose(kind)
        packet.choose(_site(observation, kind, packet.stage.options))
        for g, units in costs.items():
            stock[g] -= units
    return tuple(packet.choice().get("actions", ()))


def economy(view):
    return _combine(view, economic_packet)


def protected(view, plan):
    """Do not cancel a project that did not exist in this actor's opening."""
    for decision in plan.settlements:
        old = {p["project_id"] for p in view.settlements[decision.settlement_id]["projects"]}
        if any(a["type"] == "cancel_project" and a["project_id"] not in old for a in decision.actions):
            return False
    return True


def plans(view):
    """Same faction-v2 baseline plus explicit economy option, without self-cancellation."""
    unique = {p.key: p for p in faction_v2(view) if protected(view, p)}
    economic = economy(view)
    unique.setdefault(economic.key, economic)
    return tuple(unique.values())
