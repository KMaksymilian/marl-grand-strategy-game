"""Views of one actor's visible opening state. Never join observations across actors."""

import json
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


@dataclass(frozen=True)
class Catalog:
    version: str
    _rows: tuple[dict, ...]

    @property
    def rows(self):
        # Consumers may mutate their own tensor input without poisoning later actors.
        return deepcopy(self._rows)

    def select(self, kinds):
        return [deepcopy(row) for row in self._rows if row["building_type"] in kinds]


class CatalogCache:
    """Bounded per experiment. Version the actual visible definitions, even on rules changes."""

    def __init__(self, capacity=8):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("catalog capacity must be positive")
        self._capacity = capacity
        self._entries = OrderedDict()
        self._lock = Lock()
        self.hits = self.misses = 0

    def split(self, observation):
        catalog, dynamic, _ = self.lookup(observation)
        return catalog, dynamic

    def lookup(self, observation):
        dynamic = dict(observation)
        rows = dynamic.pop("building_types", ())
        key = sha256(json.dumps(rows, sort_keys=True, allow_nan=False,
                                separators=(",", ":")).encode()).hexdigest()
        with self._lock:
            hit = key in self._entries
            if hit:
                self.hits += 1
                self._entries.move_to_end(key)
            else:
                self.misses += 1
                self._entries[key] = Catalog(key, tuple(deepcopy(rows)))
                if len(self._entries) > self._capacity:
                    self._entries.popitem(last=False)
            return self._entries[key], dynamic, hit


def table(rows):
    """Keep row order and all common columns, retaining optional fields verbatim."""
    if not rows:
        return []
    columns = sorted(set.intersection(*(set(row) for row in rows)))
    keys = set(columns)
    return {
        "columns": [*columns, "extras"],
        "rows": [[*(row[k] for k in columns), {k: v for k, v in row.items() if k not in keys}]
                 for row in rows],
    }


def economy(obs):
    """Describe actual flows separately from opening stock minus one turn's stated needs."""
    stock = obs["inventory"]
    stored = stock.get("stored", {})
    needs = obs.get("needs_per_turn", {})
    result = {
        "stock": stored, "needs": needs,
        "stock_minus_needs": {r: stored.get(r, 0) - needs.get(r, 0) for r in sorted(stored.keys() | needs.keys())},
        "capacity": stock.get("capacity"),
        "storage_fraction": stock["stored_total"] / stock["capacity"] if stock.get("capacity") else None,
    }
    last = obs.get("last_turn")
    if last:
        fields = ("produced", "population_consumed", "production_consumed", "project_consumed")
        resources = sorted({r for field in fields for r in last[field]})
        result["last_production_minus_consumption"] = {
            r: last["produced"].get(r, 0) - sum(last[f].get(r, 0) for f in fields[1:]) for r in resources
        }
        result["last_satisfaction_percent"] = last["satisfaction_percent"]
        result["last_missing_needs"] = last["missing_needs"]
    return result


def overview(obs):
    if "inventory" in obs:
        summary = {k: obs[k] for k in ("population", "happiness", "gold", "workforce", "nation") if k in obs}
        summary.update(economy(obs))
        summary.update(buildings=len(obs["buildings"]), projects=len(obs["projects"]),
                       buildable_tiles=sum(tile["buildable"] for tile in obs["territory"]),
                       markets=len(obs.get("trade", {}).get("known_markets", ())))
        return summary
    return {k: obs[k] for k in ("capital", "capital_loss_turns", "tax_rate", "treasury", "stock",
                                "war_weariness", "settlements", "other_nations") if k in obs}


def details(obs, catalog, stage, selected, fields):
    """Filter only within an actor's snapshot, leaving all choices to CandidatePacket."""
    params = dict(selected)
    kind = params["type"]
    result = {k: obs[k] for k in fields if k in obs}
    if stage.parameter == "site":
        return {"building": catalog.select([params["building_type"]]),
                "sites": table([dict(obs["territory"][i], site=i) for i in stage.options])}
    if "building_id" in params and "buildings" in result:
        result["buildings"] = [b for b in result["buildings"] if b["building_id"] == params["building_id"]]
    if "building_types" in fields:
        kinds = (set(stage.options) if stage.parameter == "building_type"
                 else {b["building_type"] for b in result.get("buildings", ())})
        result["building_types"] = table(catalog.select(kinds))
    if "settlement_id" in params and "settlements" in result:
        result["settlements"] = [s for s in result["settlements"] if s["settlement_id"] == params["settlement_id"]]
    if "inventory" in result and kind != "set_storage_order":
        result["inventory"] = economy(obs)
    if kind in ("order_caravan", "publish_market_offers"):
        trade = result["trade"] = dict(obs["trade"])
        if "receiver_id" in params:
            result.pop("trade_partners", None)
            trade["known_markets"] = [m for m in trade["known_markets"] if m["market"] == params["receiver_id"]]
        if stage.parameter in ("units", "price_per_unit", "side"):
            resource = params["resource"]
            result["inventory"] = {"stock": obs["inventory"]["stored"].get(resource, 0),
                                   "needs": obs["needs_per_turn"].get(resource, 0)}
            trade["known_markets"] = [
                dict(m, offers={resource: m["offers"][resource]} if resource in m["offers"] else {})
                for m in trade["known_markets"]
            ]
    return result


def _records(rows):
    """Keep row order and optional fields. Expand repeated nested keys only once."""
    if isinstance(rows, list) and (len(rows) < 2 or not all(isinstance(row, dict) for row in rows)):
        return rows
    data = table(rows) if isinstance(rows, list) else rows
    if not data or not isinstance(data, dict) or "columns" not in data:
        return rows
    columns, values = data["columns"], data["rows"]
    if len(values) < 2:
        return rows
    header = []
    result = [[] for _ in values]
    for key, cells in zip(columns, zip(*values, strict=True), strict=True):
        if key == "extras" and not any(cells):
            continue
        if key in ("position", "occupancy", "relation") and all(
            isinstance(cell, dict) and cell and cell.keys() == cells[0].keys() for cell in cells
        ):
            fields = sorted(cells[0])
            header.extend(f"{key}.{field}" for field in fields)
            for row, cell in zip(result, cells):
                row.extend(cell[field] for field in fields)
        else:
            header.append(key)
            for row, cell in zip(result, cells):
                row.append(cell)
    if not header or header == ["extras"]:
        return rows
    return {"columns": header, "rows": result}


def _resources(view, observation):
    """Missing cells are absent map entries. Explicit zero and last-turn flows survive."""
    result = dict(view)
    if observation["inventory"].get("pending"):
        result["pending"] = observation["inventory"]["pending"]
    last = observation.get("last_turn") or {}
    if last.get("trade_reserved"):
        result["last_trade_reserved"] = last["trade_reserved"]
    fields = [k for k in ("stock", "needs", "stock_minus_needs",
                          "last_production_minus_consumption", "last_trade_reserved", "pending")
              if k in result]
    names = sorted({name for field in fields for name in result[field]})
    if names:
        maps = {field: result[field] for field in fields}
        resources = {
            "columns": ["resource", *fields],
            "rows": [[name, *(m.get(name) for m in maps.values())] for name in names],
        }
        # A table of mostly absent cells can be larger than separate sparse maps.
        if len(compact({"resources": resources}).encode()) < len(compact(maps).encode()):
            for key in fields:
                del result[key]
            result["resources"] = resources
    return result


def compress_state(state, observation):
    """Stage II Jev view of a single actor after overview/details filtering."""
    result = dict(state)
    if state["ordered_commands"]:
        result["commands_pending"] = True
    if "sites" in state:
        result["sites"] = _records(state["sites"])
    view = dict(state["opening_observation"])
    if "stock_minus_needs" in view:
        view = _resources(view, observation)
    elif "stock_minus_needs" in view.get("inventory", {}):
        view["inventory"] = _resources(view["inventory"], observation)
    for key in ("sites", "territory", "trade_partners", "buildings", "building_types",
                "projects", "settlements", "troops"):
        if isinstance(view.get(key), (dict, list)):
            view[key] = _records(view[key])
    for section, records, mapping, id_field in (
        ("trade", ("market_offers", "known_markets"), None, None),
        ("military", ("armies", "recruitments"), "conscription", "settlement_id"),
        ("diplomacy", ("incoming_proposals", "outgoing_proposals"), "relations", "nation_id"),
    ):
        if section not in view:
            continue
        part = dict(view[section])
        for key in records:
            if key in part:
                part[key] = _records(part[key])
        if mapping and len(part.get(mapping, {})) > 1:
            part[mapping] = _records([{id_field: key, **value} for key, value in part[mapping].items()])
        if "known_markets" in part:
            part["historical_markets"] = part.pop("known_markets")
        view[section] = part
    result["opening_observation"] = view
    return result
