"""Actor-local decision projection v1. CandidatePacket still owns legality."""
import json
from functools import lru_cache
from typing import TypedDict

from ..algorithms.td_falcon.partition import CONTEXTS
from .encoding import dynamic as d, observation
from .profiles import _BIOMES
from .observations import CatalogCache, details, overview
from .numeric import _scale
from .sequential import DecisionState


class Candidate(TypedDict):
    index: int
    value: object
    features: dict[str, float]


class Context(TypedDict):
    version: int
    role: str
    context: str
    parameter: str
    pending: dict
    history: list
    remaining_commands: int
    features: dict[str, float]
    candidates: list[Candidate]


GROUPS = {
    "storage": ("set_storage_order",),
    "workers": ("set_building_workers",),
    "recipe": ("set_building_recipe",),
    "construction": ("construct", "upgrade", "demolish", "cancel_project"),
    "trade": ("publish_market_offers", "order_caravan", "clear_market_offers"),
}


_catalog = CatalogCache()


@lru_cache(maxsize=8)
def _snapshot(raw):
    # Private read-only projection. Neither the cache nor its rows escape to the backend.
    obs = json.loads(raw)
    catalog, dynamic = _catalog.split(obs)
    return obs, catalog, dynamic


def family(state):
    name = state.head.stage.parameter
    if name == "type":
        return "command"
    if name == "site":
        return "site"
    kind = d._pending(state).get("type")
    return next((k for k, kinds in GROUPS.items() if kind in kinds), "other")


def share(x, y):
    """Bounded ratio: equality at .5, positive numerator over zero at 1."""
    return x / (x + y) if x + y else 0.


def _economic(obs, group, pending, relative):
    inv = obs.get("inventory", {})
    last = obs.get("last_turn") or {}
    stock = inv.get("stored", {})
    needs = obs.get("needs_per_turn", {})
    total, cap = inv.get("stored_total", 0), inv.get("capacity", 0)
    work = obs.get("workforce", {})
    workers = group in ("command", "workers", "recipe", "construction")
    general = group in ("command", "construction")
    trade = group in ("command", "trade")
    storage = group == "storage"
    local = group != "site"
    selected = pending.get("resource") if trade else None
    limits = obs.get("trade", {}).get("limits") or {}
    building = d._row(obs, "buildings", "building_id", pending.get("building_id"))
    bp = d._row(obs, "building_types", "building_type", building.get("building_type"))
    relevant = {r for recipe in bp.get("recipes", ()) for field in ("inputs", "outputs")
                for r in recipe.get(field, {})}
    out = dict(
        cargo=_scale(limits.get("caravan_cargo", 0)) if trade else 0.,
        slots=_scale(limits.get("offer_slots", 0)) if trade else 0.,
        in_transit=_scale(obs.get("trade", {}).get("caravans_in_transit", 0)) if trade else 0.,
        pending_known=local and "pending" in inv,
        loss_known=local and "lost" in last,
        capacity_known=local and "capacity" in inv,
        positive_capacity=local and cap > 0,
        capacity=_scale(cap) if local and not relative else 0.,
        fullness=share(total, cap) if local else 0.,
        overflow=local and total > cap,
        last_known=local and obs.get("last_turn") is not None,
        needs_known=local and "needs_per_turn" in obs,
        stock_known=local and "stored" in inv,
        happiness=(obs.get("happiness") or 0)/100 if group == "command" else 0.,
        satisfaction=min(1., last.get("satisfaction_percent", 0)) if group == "command" else 0.,
        population=_scale(obs.get("population", 0)) if general and not relative else 0.,
        gold=_scale(obs.get("gold", 0)) if trade else 0.,
        markets=_scale(len(obs.get("trade", {}).get("known_markets", ()))) if trade else 0.,
        routes=_scale(sum(t.get("trade_allowed", False) for t in obs.get("trade_partners", ()))) if trade else 0.,
        projects=_scale(len(obs.get("projects", ()))) if general else 0.,
        sites=_scale(sum(t.get("buildable", False) for t in obs.get("territory", ()))) if general else 0.,
        active=_scale(sum(b.get("active", False) for b in obs.get("buildings", ()))) if general else 0.,
        workforce=_scale(work.get("available", 0)) if workers and not relative else 0.,
        staffing=share(work.get("requested", 0), work.get("available", 0)) if workers else 0.,
        idle=workers and work.get("available", 0) > work.get("requested", 0),
    )
    order = inv.get("storage_order", ())
    for r in observation.RESOURCES:
        keep = local and (selected is None or selected == r) and (not building or r in relevant or general)
        x, y = stock.get(r, 0), needs.get(r, 0)
        loss = last.get("lost", {}).get(r, 0)
        flow = last.get("produced", {}).get(r, 0)
        used = sum(last.get(k, {}).get(r, 0) for k in
                   ("population_consumed", "production_consumed", "project_consumed"))
        out["stock."+r] = (share(x, y) if relative else _scale(x)) if keep else 0.
        out["need."+r] = (float(y > 0) if relative else _scale(y)) if keep else 0.
        out["loss."+r] = (share(loss, x) if relative else _scale(loss)) if keep else 0.
        out["output."+r] = (share(flow, used+y) if relative else _scale(flow)) if keep else 0.
        out["used."+r] = (share(used, x) if relative else _scale(used)) if keep else 0.
        arriving = inv.get("pending", {}).get(r, 0)
        out["pending."+r] = (share(arriving, cap) if relative else _scale(arriving)) if keep else 0.
        out["priority."+r] = (1+order.index(r))/len(order) if storage and r in order else 0.
    return {k: float(v) for k, v in out.items()}


def _candidate(obs, params):
    b = d._row(obs, "buildings", "building_id", params.get("building_id"))
    kind = params.get("building_type", b.get("building_type"))
    bp = d._row(obs, "building_types", "building_type", kind)
    recipes = bp.get("recipes", ())
    recipe_id = params.get("recipe_id", b.get("selected_recipe_id"))
    stock = obs.get("inventory", {}).get("stored", {})
    needs = obs.get("needs_per_turn", {})
    project = d._row(obs, "projects", "project_id", params.get("project_id"))
    resource = params.get("resource")
    last = obs.get("last_turn") or {}
    tile_id = params.get("site")
    tile = obs["territory"][tile_id] if tile_id is not None else {}
    biome = _BIOMES.get(tile.get("elevation"), {}).get(tile.get("moisture"))
    efficiency = (bp.get("biome_efficiencies") or {}).get(biome)
    out = dict(project_due=_scale(sum(project.get("remaining_resources", {}).values())),
               reserved=_scale(last.get("trade_reserved", {}).get(resource, 0)),
               received=_scale(last.get("trade_received", {}).get(resource, 0)),
               lost=_scale(last.get("lost", {}).get(resource, 0)),
               efficiency_known=efficiency is not None, efficiency=share(efficiency or 0, 1),
               current=_scale(b.get("current_workers", 0)),
               productivity=min(1., b.get("location_productivity", 0)),
               coast_required=bp.get("requires_coast", False),
               coast=tile.get("coastal", False),
               cost=_scale(sum(bp.get("construction_resources", {}).values())),
               recipe_count=_scale(len(recipes)))
    for field in ("inputs", "outputs"):
        values = {r: v for recipe in recipes if recipe_id is None or recipe["id"] == recipe_id
                  for r, v in recipe.get(field, {}).items()}
        out[field+".amount"] = _scale(sum(values.values()))
        out[field+".short"] = any(stock.get(r, 0) < (v if field == "inputs" else needs.get(r, 0))
                                    for r, v in values.items())
        d._bits(out, field, d._code(d.RESOURCE, min(values, default=None)), 5)
    for field, vocab in (("elevation", ("plains", "mountain", "lowland", "highland")),
                         ("moisture", ("dry", "normal", "humid", "wet")), ("deposit", d.RESOURCE)):
        d._bits(out, field, d._code(vocab, tile.get(field)), 5)
    return {k: float(v) for k, v in out.items()}


def provide(state: DecisionState, *, relative=False, enriched=False) -> Context:
    obs, catalog, dynamic = _snapshot(state.observation)
    group = family(state)
    pending = d._pending(state)
    name = state.head.stage.parameter
    features = {f"context.{k}": float(k == group) for k in CONTEXTS}
    features.update(d._stage(state, pending.get("type")))
    features.update(d._history(state, False))
    features.update(left=_scale(state.remaining_commands), options=_scale(len(state.head.valid_indices)))
    if state.role == "settlement":
        features.update(_economic(obs, "command" if enriched and group != "storage" else group,
                                  {} if enriched else pending, relative))
        if group == "site":
            # Use the same actor-visible catalogue and site subset as the staged text baseline.
            view = details(dynamic, catalog, state.head.stage, pending, ())
            obs = dict(obs, building_types=view["building"])
        elif group == "command" and {"inventory", "buildings", "projects", "territory"} <= obs.keys():
            if "stored_total" in obs["inventory"] and not obs.get("last_turn"):
                features["markets"] = _scale(overview(dynamic)["markets"])
    if enriched or state.role == "nation":
        features.update({"base."+k: v for k, v in observation.features(state.role, obs, False).items()})
        features.update({"dynamic."+k: v for k, v in d.features(state, obs, False).items()})
    # Site resolution must not leak stock via material affordability.
    if group == "site" and not enriched:
        obs = {"territory": obs["territory"], "building_types": obs["building_types"]}
    features.update(d._context(obs, pending, True))
    features.update(_candidate(obs, pending))
    candidates = []
    for index in state.head.valid_indices:
        value = state.head.stage.options[state.head.local_index(index)]
        fields = d.action(state, obs, True, index)
        fields.update(_candidate(obs, {**pending, name: value}))
        candidates.append(Candidate(index=index, value=value, features=fields))
    return Context(version=1, role=state.role, context=group, parameter=name, pending=pending,
                   history=[(s.head.stage.parameter, s.value) for s in state.history],
                   remaining_commands=state.remaining_commands, features=features, candidates=candidates)
