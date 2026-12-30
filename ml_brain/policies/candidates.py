"""Resolve actor-local, ordered candidate selections to canonical game actions."""

from collections.abc import Sequence
from copy import copy, deepcopy
from dataclasses import dataclass
from struct import pack, unpack
from typing import cast

from ml_brain.connection.contracts import (
    Action, CandidateValue, DecisionContext, JsonObject, NationCandidates, NationChoice, NationObservation,
    ParameterRange, ParameterValues, SettlementCandidates, SettlementObservation,
)


class InvalidChoiceError(ValueError):
    """The entire choice is unusable as a role decision."""


@dataclass(frozen=True)
class CandidateStage:
    """One parameter and its ordered values in the current packet context."""

    parameter: str
    options: Sequence[CandidateValue]
    # Stable policy slots, including holes for illegal or duplicate levels.
    slots: tuple[int, ...] = ()
    levels: tuple[CandidateValue, ...] = ()


_BUILTIN_PARAMETERS = {
    "stop": (),
    "construct": ("building_type", "site"),
    "subsidize": ("settlement_id", "gold"),
}
_OFFER_FIELDS = ("resource", "side", "units", "price_per_unit")
COMPOUND_FIELDS = {
    "split_army": ("units", ("unit_index",)),
    "publish_market_offers": ("offers", _OFFER_FIELDS),
    "order_caravan": ("offers", _OFFER_FIELDS),
}
COMPLETE_COMPOUND_FIELDS = {
    **COMPOUND_FIELDS,
    "set_storage_order": ("order", ("resource",)),
    "subsidize": ("resources", ("resource", "amount")),
}
SCALAR_ITEMS = {"split_army", "set_storage_order"}


def _contains(domain: ParameterValues | ParameterRange, value: CandidateValue) -> bool:
    if "values" in domain:
        return type(value) is type(domain["values"][0]) and value in domain["values"]
    return type(value) is int and domain["min"] <= value <= domain["max"]


@dataclass(frozen=True)
class _IntegerOptions(Sequence[int]):
    """Index a disjoint union of ranges without materializing its integers."""

    ranges: tuple[range, ...]

    def __len__(self) -> int:
        return sum(map(len, self.ranges))

    def __getitem__(self, index: int | slice) -> int | tuple[int, ...]:
        if isinstance(index, slice):
            return tuple(self[item] for item in range(*index.indices(len(self))))
        offset = index if index >= 0 else index + len(self)
        if offset >= 0:
            for values in self.ranges:
                if offset < len(values):
                    return values[offset]
                offset -= len(values)
        raise IndexError("candidate option index is out of range")

    def __contains__(self, value: object) -> bool:
        return type(value) is int and any(value in values for values in self.ranges)

    def index(self, value: int, start: int = 0, stop: int | None = None) -> int:
        first, last, _ = slice(start, stop).indices(len(self))
        offset = 0
        for values in self.ranges:
            if type(value) is int and value in values:
                position = offset + value - values.start
                if first <= position < last:
                    return position
                break
            offset += len(values)
        raise ValueError(f"{value!r} is not an available candidate option")


def _parameter_options(
    domains: list[ParameterValues | ParameterRange], excluded: set[CandidateValue] | None = None,
) -> Sequence[CandidateValue]:
    if all("values" in domain for domain in domains):
        return tuple(dict.fromkeys(
            value for domain in domains for value in domain["values"] if excluded is None or value not in excluded
        ))
    intervals = []
    for domain in domains:
        if "values" in domain:
            intervals.extend((cast(int, value), cast(int, value)) for value in domain["values"])
        else:
            intervals.append((domain["min"], domain["max"]))
    merged: list[range] = []
    for lower, upper in sorted(intervals):
        if merged and lower <= merged[-1].stop:
            old = merged.pop()
            merged.append(range(old.start, max(old.stop, upper + 1)))
        else:
            merged.append(range(lower, upper + 1))
    if excluded:
        remaining = []
        excluded_integers = sorted(cast(set[int], excluded))
        for values in merged:
            lower = values.start
            for value in excluded_integers:
                if value in values:
                    if lower < value:
                        remaining.append(range(lower, value))
                    lower = value + 1
            if lower < values.stop:
                remaining.append(range(lower, values.stop))
        merged = remaining
    return merged[0] if len(merged) == 1 else _IntegerOptions(tuple(merged))


class CandidatePacket:
    """Update the domains as the actor claims sites, placement slots and gold."""

    def __init__(
        self, observation: NationObservation | SettlementObservation, context: DecisionContext,
    ) -> None:
        if (
            context.candidates is None
            or observation.get("turn") != context.turn
            or observation.get(f"{context.role}_id") != context.entity_id
        ):
            raise InvalidChoiceError("candidate packet requires its actor's opening observation")
        self._nation = context.role == "nation"
        self._limit = context.command_limit
        self._stopped = False
        self._pending: dict[str, CandidateValue] = {}
        self._actions: list[Action] = []
        self._claimed: set[int] = set()
        self._extra = deepcopy(context.candidates.get("actions", {}))
        self._complete = context.decision_contract_version == 3
        self._compound = COMPLETE_COMPOUND_FIELDS if self._complete else COMPOUND_FIELDS
        self._max_workers: dict[int, int] = {}
        self._items: list[dict[str, CandidateValue]] = []
        self._used_items: set[CandidateValue] = set()
        self._reviewing_items = False
        if context.role == "settlement":
            candidates = cast(SettlementCandidates, context.candidates)
            settlement = cast(SettlementObservation, observation)
            self._groups = deepcopy(candidates["construct"])
            self._limits = candidates["construction_limits"].copy()
            self._positions = tuple(tile["position"].copy() for tile in settlement["territory"])
            self._max_workers = {
                row["building_id"]: row["max_workers"] for row in settlement.get("buildings", ())
            }
            self._subsidy = None
            self._gold = 0
            self._trade_limits = settlement.get("trade", {}).get("limits") or {}
            self._caravan_units = 0
            self._caravan_slots = candidates.get("caravan_slots")
            if self._complete:
                self._init_projects(settlement)
        else:
            self._groups = []
            self._limits = {}
            self._positions = ()
            self._subsidy = deepcopy(cast(NationCandidates, context.candidates)["subsidize"])
            nation = cast(NationObservation, observation)
            self._gold = nation["treasury"]
            self._stock = nation.get("stock", {}).copy()
            self._receiver_space = {
                row["settlement_id"]: row["free_capacity"] for row in nation.get("settlements", ())
            }
            self._receiver_gold = {
                row["settlement_id"]: row["gold"] for row in nation.get("settlements", ())
            }

    def nation_budget(self) -> tuple[int | None, tuple[tuple[str, int], ...]]:
        """Snapshot only reservations already accounted for by the cursor."""
        return (self._gold, tuple(sorted(self._stock.items()))) if self._nation else (None, ())

    def _init_projects(self, settlement: SettlementObservation) -> None:
        self._next_project = settlement["next_project_id"]
        placement_limits = {
            row["building_type"]: (row.get("passive_rules") or {}).get("limit")
            for row in settlement["building_types"]
        }
        self._building_groups = {
            kind: limit["group"] for kind, limit in placement_limits.items() if limit
        }
        self._limits.update({limit["group"]: limit["maximum"] for limit in placement_limits.values() if limit})
        self._building_types = {row["building_id"]: row["building_type"] for row in settlement["buildings"]}
        for kind in self._building_types.values():
            if kind in self._building_groups:
                self._limits[self._building_groups[kind]] -= 1
        self._building_sites = {}
        self._project_sites = {}
        for site, tile in enumerate(settlement["territory"]):
            occupant = tile["occupancy"]
            if occupant["state"] == "own_building":
                self._building_sites[occupant["building_id"]] = site
                self._claimed.add(site)
            elif occupant["state"] == "own_construction":
                self._project_sites[occupant["project_id"]] = site
                self._claimed.add(site)
        self._project_groups = {}
        self._project_buildings = {}
        for project in settlement["projects"]:
            target = project["target"]
            group = self._building_groups.get(target.get("building_type"))
            if target["kind"] == "upgrade" and group == self._building_groups.get(
                self._building_types.get(target["building_id"]),
            ):
                group = None
            if target["kind"] == "upgrade":
                self._project_buildings[project["project_id"]] = target["building_id"]
            self._project_groups[project["project_id"]] = group
            if group in self._limits:
                self._limits[group] -= 1

    def _update_projects(self, action: Action) -> None:
        kind = action["type"]
        if kind in ("construct", "upgrade"):
            project = self._next_project
            self._next_project = None if project == 2**32 - 1 else project + 1
            group = self._building_groups.get(action["building_type"])
            if kind == "construct":
                self._project_sites[project] = self._pending["site"]
            else:
                self._project_buildings[project] = action["building_id"]
                previous = self._building_groups.get(self._building_types[action["building_id"]])
                if group == previous:
                    group = None
                if group in self._limits:
                    self._limits[group] -= 1
            self._project_groups[project] = group
        elif kind == "cancel_project":
            self._project_buildings.pop(action["project_id"], None)
            self._release_project(action["project_id"])
        elif kind == "demolish":
            building = action["building_id"]
            site = self._building_sites.pop(building, None)
            if site is not None:
                self._claimed.remove(site)
            group = self._building_groups.get(self._building_types.pop(building))
            if group in self._limits:
                self._limits[group] += 1
            for project, target in tuple(self._project_buildings.items()):
                if target == building:
                    del self._project_buildings[project]
                    self._release_project(project)
            for target_kind in ("demolish", "set_building_workers", "set_building_recipe", "upgrade"):
                rows = self._extra.get(target_kind, [])
                for row in rows:
                    row[0]["values"] = [value for value in row[0]["values"] if value != building]
                if rows:
                    self._extra[target_kind] = [row for row in rows if row[0]["values"]]
                    if not self._extra[target_kind]:
                        del self._extra[target_kind]

    def _release_project(self, project: int) -> None:
        site = self._project_sites.pop(project, None)
        if site is not None:
            self._claimed.remove(site)
        group = self._project_groups.pop(project)
        if group in self._limits:
            self._limits[group] += 1

    @property
    def stage(self) -> CandidateStage | None:
        """Return the next applicable stage, or end after STOP or the command limit."""
        if self._stopped or len(self._actions) == self._limit:
            return None
        kind = cast(str | None, self._pending.get("type"))
        if kind == "construct":
            sites = self.construction_sites()
            building_type = self._pending.get("building_type")
            if building_type is None:
                return CandidateStage("building_type", tuple(sites))
            return CandidateStage("site", sites[cast(str, building_type)])
        if kind == "subsidize" and self._subsidy is not None:
            if "settlement_id" not in self._pending:
                return CandidateStage("settlement_id", tuple(self._subsidy["settlement_ids"]))
            return CandidateStage("gold", range(1, min(self._gold, self._subsidy["gold_max"]) + 1))
        if kind is not None:
            if self._complete and self._reviewing_items:
                return self._review_stage(kind)
            next_stage = self._extra_stage(kind)
            if self._reviewing_items:
                required = 2 if kind == "split_army" else 1
                return CandidateStage("more", ("done", "add") if len(next_stage.options) >= required else ("done",))
            return next_stage
        types = ["stop"]
        if self._subsidy is not None and self._gold:
            types.append("subsidize")
        if self.construction_sites():
            types.append("construct")
        return CandidateStage("type", (*types, *(kind for kind in self._extra if self._available(kind))))

    def _available(self, kind: str) -> bool:
        if not self._complete:
            return True
        if kind == "subsidize":
            return bool(self._gold or any(self._stock.values()))
        if kind == "order_caravan":
            return self._caravan_slots is None or (
                self._caravan_slots > 0 and self._remaining_trade_units(kind) > 0
            )
        if kind == "upgrade":
            return self._next_project is not None and bool(self._upgrade_options())
        if kind == "cancel_project":
            return bool(self._project_groups)
        return True

    def _upgrade_options(self) -> dict[int, tuple[str, ...]]:
        pending = set(self._project_buildings.values())
        options = {}
        for row in self._extra["upgrade"]:
            building = row[0]["values"][0]
            if building in pending:
                continue
            previous = self._building_groups.get(self._building_types[building])
            targets = tuple(
                kind for kind in row[1]["values"]
                if self._building_groups.get(kind) == previous
                or self._limits.get(self._building_groups.get(kind), 1) > 0
            )
            if targets:
                options[building] = targets
        return options

    @property
    def pending(self):
        return self._pending.copy()

    @property
    def items(self):
        return tuple(item.copy() for item in self._items)

    def _trade_prefix(self):
        """One non-final trade field. The cursor writes only its pending parameters."""
        if (self._pending.get("type") not in ("order_caravan", "publish_market_offers")
                or self.stage.parameter not in ("receiver_id", "resource", "units")):
            raise InvalidChoiceError("expected an unfinished trade prefix")
        branch = copy(self)
        branch._pending = self.pending
        return branch

    def remaining_trade_units(self, kind):
        if self._trade_limits:
            return self._remaining_trade_units(kind)
        return None

    def _remaining_trade_units(self, kind: str) -> int:
        if kind == "publish_market_offers":
            remaining = self._trade_limits["open_offer_units"]
        else:
            # V3 uses the remaining opening cargo allowance for every caravan row.
            remaining = self._extra[kind][0][-2]["max"] - self._caravan_units
        return remaining - sum(cast(int, item["units"]) for item in self._items)

    def _review_stage(self, kind: str) -> CandidateStage:
        if not self._parameters(kind):
            return CandidateStage("more", ("done",))
        options = self._extra_stage(kind).options
        can_add = len(options) >= (2 if kind == "split_army" else 1)
        can_finish = bool(self._items)
        if kind == "set_storage_order":
            can_finish = not can_add
        elif kind == "subsidize":
            can_finish = bool(self._items or self._pending["gold"])
        elif kind == "publish_market_offers":
            can_finish = True
            if self._trade_limits:
                can_add = (
                    can_add and len(self._items) < self._trade_limits["offer_slots"]
                    and self._remaining_trade_units(kind) > 0
                )
        elif kind == "order_caravan":
            can_finish = self._caravan_funded()
            if self._trade_limits:
                can_add = can_add and self._remaining_trade_units(kind) > 0
        return CandidateStage("more", tuple(
            value for value, allowed in (("done", can_finish), ("add", can_add)) if allowed
        ))

    def _caravan_funded(self) -> bool:
        return any(item["side"] == "sell" or item["price_per_unit"] for item in self._items)

    def _extra_stage(self, kind: str) -> CandidateStage:
        step = len(self._pending) - 1
        params = self._extra[kind]
        name = params[0][step]["name"]
        domains = [row[step] for row in params if all(
            _contains(domain, self._pending[domain["name"]]) for domain in row[:step]
        )]
        excluded = self._used_items if kind in self._compound and name == self._compound[kind][1][0] else None
        if self._complete:
            if kind == "cancel_project":
                return CandidateStage(name, tuple(sorted(self._project_groups)))
            if kind == "upgrade":
                options = self._upgrade_options()
                return CandidateStage(name, tuple(options) if step == 0 else options[self._pending["building_id"]])
            if kind == "subsidize":
                if name == "resource":
                    excluded = self._used_items | {""} | {key for key, amount in self._stock.items() if not amount}
                elif name == "gold":
                    return CandidateStage(name, range(0 if any(self._stock.values()) else 1, min(
                        self._gold, cast(ParameterRange, domains[0])["max"],
                    ) + 1))
                elif name == "amount":
                    resource = cast(str, self._pending["resource"])
                    return CandidateStage(name, range(1, self._stock[resource] + 1))
            if kind in ("publish_market_offers", "order_caravan") and name == "units" and self._trade_limits:
                return CandidateStage(name, range(1, self._remaining_trade_units(kind) + 1))
            if kind == "order_caravan" and name == "price_per_unit":
                available_resources = len(cast(ParameterValues, params[0][1])["values"])
                last_item = available_resources == len(self._items) + 1 or (
                    self._trade_limits and self._remaining_trade_units(kind) == self._pending["units"]
                )
                if self._pending["side"] == "buy":
                    gold = sum(
                        cast(int, item["units"]) * cast(int, item["price_per_unit"])
                        for item in self._items if item["side"] == "buy"
                    )
                    maximum = min(
                        cast(ParameterRange, domains[0])["max"],
                        (2**64 - 1 - gold) // cast(int, self._pending["units"]),
                    )
                    minimum = int(bool(last_item) and not self._caravan_funded())
                    return CandidateStage(name, range(minimum, maximum + 1))
        return CandidateStage(name, _parameter_options(domains, excluded))

    def construction_sites(self) -> dict[str, tuple[int, ...]]:
        if self._complete and self._groups and self._next_project is None:
            return {}
        sites_by_type = {}
        for group in self._groups:
            limit_group = group.get("limit_group")
            if limit_group is not None and self._limits[limit_group] <= 0:
                continue
            sites = tuple(site for site in group["sites"] if site not in self._claimed)
            if sites:
                sites_by_type[group["building_type"]] = sites
        return sites_by_type

    def _parameters(self, kind: str) -> tuple[str, ...]:
        if kind in _BUILTIN_PARAMETERS and not (self._complete and kind == "subsidize"):
            return _BUILTIN_PARAMETERS[kind]
        return tuple(domain["name"] for domain in self._extra[kind][0])

    def choose(self, value: CandidateValue) -> None:
        """Choose one value and resolve the action when all parameters are known."""
        stage = self.stage
        if stage is None:
            raise InvalidChoiceError("candidate packet is already finished")
        # bool is an int subclass, but a proposal response and a numeric ID are distinct choices.
        if not stage.options or type(value) is not type(stage.options[0]) or value not in stage.options:
            raise InvalidChoiceError(f"unavailable value for {stage.parameter}")
        if stage.parameter == "more":
            self._reviewing_items = False
            if value == "done":
                self._finish(cast(str, self._pending["type"]))
            return
        self._pending[stage.parameter] = value
        kind = cast(str, self._pending["type"])
        parameters = self._parameters(kind)
        if kind == "stop":
            self._stopped = True
        elif kind not in self._compound:
            if len(self._pending) == len(parameters) + 1:
                self._finish(kind)
        else:
            fields = self._compound[kind][1]
            if parameters and len(self._pending) == len(parameters) + 1:
                item = {field: self._pending.pop(field) for field in fields}
                self._items.append(item)
                self._used_items.add(item[fields[0]])
                self._reviewing_items = True
            elif self._complete and len(self._pending) == max(0, len(parameters) - len(fields)) + 1:
                self._reviewing_items = True

    def _finish(self, kind: str) -> None:
        action = self._resolve(kind)
        if self._complete and kind in ("construct", "upgrade", "cancel_project", "demolish"):
            self._update_projects(action)
        self._actions.append(action)
        self._pending.clear()
        self._items.clear()
        self._used_items.clear()

    def _resolve_subsidy(self) -> Action:
        gold = cast(int, self._pending["gold"])
        if not self._complete:
            self._gold -= gold
            return {**self._pending, "resources": {}}
        recipient = cast(int, self._pending["settlement_id"])
        accepted_gold = min(gold, (2**64 - 1) - self._receiver_gold[recipient])
        self._receiver_gold[recipient] += accepted_gold
        self._gold -= accepted_gold
        resources = {cast(str, item["resource"]): cast(int, item["amount"]) for item in self._items}
        space = self._receiver_space[recipient]
        for row in self._extra["subsidize"]:
            resource = cast(str, cast(ParameterValues, row[2])["values"][0])
            if resource in resources:
                accepted = min(space, resources[resource])
                self._stock[resource] -= accepted
                space -= accepted
        self._receiver_space[recipient] = space
        return {**self._pending, "resources": resources}

    def _resolve(self, kind: str) -> Action:
        match kind:
            case "construct":
                return self._construct(cast(int, self._pending["site"]))
            case "subsidize":
                return self._resolve_subsidy()
            case "set_tax_rate":
                if self._complete:
                    return {"type": kind, "rate": unpack(">f", pack(">I", self._pending["rate_bits"]))[0]}
                return {"type": kind, "rate": cast(int, self._pending["rate_percent"]) / 100}
            case "set_building_workers":
                if self._complete:
                    return self._pending.copy()
                building_id = cast(int, self._pending["building_id"])
                percent = cast(int, self._pending["productivity_percent"])
                workers = (self._max_workers[building_id] * percent + 50) // 100
                return {"type": kind, "building_id": building_id, "workers": workers}
            case "split_army":
                return {"type": kind, "army_id": self._pending["army_id"],
                        "units": [item["unit_index"] for item in self._items]}
            case "set_storage_order":
                return {"type": kind, "order": [item["resource"] for item in self._items]}
            case "publish_market_offers" | "order_caravan":
                action = {"type": kind, "offers": self._items.copy()}
                if kind == "order_caravan":
                    action["receiver_id"] = self._pending["receiver_id"]
                    if self._complete:
                        self._caravan_units += sum(cast(int, item["units"]) for item in self._items)
                        if self._caravan_slots is not None:
                            self._caravan_slots -= 1
                return action
            case _:
                return self._pending.copy()

    def _construct(self, site: int) -> Action:
        building_type = self._pending["building_type"]
        group = next(row for row in self._groups if row["building_type"] == building_type)
        limit_group = group.get("limit_group")
        if limit_group is not None:
            self._limits[limit_group] -= 1
        self._claimed.add(site)
        return {
            "type": "construct", "building_type": building_type,
            "position": self._positions[site].copy(),
        }

    def append(self, selection: JsonObject) -> None:
        """Apply one named selection using the same domain checks as numeric choices."""
        kind = selection.get("type") if type(selection) is dict else None
        if type(kind) is not str or (
            kind not in self._extra
            and (kind not in _BUILTIN_PARAMETERS or (self._complete and kind == "subsidize"))
        ):
            raise InvalidChoiceError("unknown candidate selection type")
        parameters = self._parameters(kind)
        if self._stopped:
            raise InvalidChoiceError("no selection may follow STOP")
        if kind in self._compound and self._complete:
            self._append_complete_items(kind, parameters, selection)
            return
        if kind in self._compound and self._compound[kind][0] in selection:
            self._append_items(kind, parameters, selection)
            return
        if selection.keys() != {"type", *parameters}:
            raise InvalidChoiceError(f"unexpected selection fields for {kind}")
        if kind == "stop" and self.stage is None:
            self._stopped = True
            return
        self.choose(kind)
        for parameter in parameters:
            self.choose(selection[parameter])
        if kind in self._compound:
            self.choose("done")

    def _append_complete_items(self, kind: str, parameters: tuple[str, ...], selection: JsonObject) -> None:
        key, fields = self._compound[kind]
        fixed = parameters[:-len(fields)]
        if selection.keys() != {"type", key, *fixed}:
            raise InvalidChoiceError(f"expected fixed fields and {key} for {kind}")
        items = selection[key]
        if kind == "subsidize":
            if type(items) is not dict:
                raise InvalidChoiceError("expected a subsidy resource map")
            items = [dict(zip(fields, (resource, amount), strict=True)) for resource, amount in items.items()]
        if type(items) is not list:
            raise InvalidChoiceError(f"expected a {key} list")
        self.choose(kind)
        for parameter in fixed:
            self.choose(selection[parameter])
        for value in items:
            item = {fields[0]: value} if kind in SCALAR_ITEMS else value
            if type(item) is not dict or item.keys() != set(fields):
                raise InvalidChoiceError(f"unexpected {key} item fields for {kind}")
            self.choose("add")
            for field in fields:
                self.choose(item[field])
        self.choose("done")

    def _append_items(self, kind: str, parameters: tuple[str, ...], selection: JsonObject) -> None:
        key, fields = COMPOUND_FIELDS[kind]
        fixed = parameters[:-len(fields)]
        if selection.keys() != {"type", key, *fixed} or type(selection[key]) is not list or not selection[key]:
            raise InvalidChoiceError(f"expected fixed fields and a nonempty {key} list for {kind}")
        self.choose(kind)
        for parameter in fixed:
            self.choose(selection[parameter])
        for index, value in enumerate(selection[key]):
            if index:
                self.choose("add")
            item = {fields[0]: value} if kind == "split_army" else value
            if type(item) is not dict or item.keys() != set(fields):
                raise InvalidChoiceError(f"unexpected {key} item fields for {kind}")
            for field in fields:
                self.choose(item[field])
        self.choose("done")

    def choice(self) -> NationChoice:
        """Return only concrete actions, preserving their selection order."""
        if self._actions:
            return {"kind": "actions", "actions": self._actions.copy()}
        return {"kind": "abstain"}
