"""Resolve actor-local, ordered candidate selections to canonical game actions."""

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import cast

from ..contracts import (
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
        self._limit = context.command_limit
        self._stopped = False
        self._pending: dict[str, CandidateValue] = {}
        self._actions: list[Action] = []
        self._claimed: set[int] = set()
        self._extra = deepcopy(context.candidates.get("actions", {}))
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
        else:
            self._groups = []
            self._limits = {}
            self._positions = ()
            self._subsidy = deepcopy(cast(NationCandidates, context.candidates)["subsidize"])
            self._gold = cast(NationObservation, observation)["treasury"]

    @property
    def stage(self) -> CandidateStage | None:
        """Return the next applicable stage, or end after STOP or the command limit."""
        if self._stopped or len(self._actions) == self._limit:
            return None
        kind = cast(str | None, self._pending.get("type"))
        if kind == "construct":
            sites = self._construction_sites()
            building_type = self._pending.get("building_type")
            if building_type is None:
                return CandidateStage("building_type", tuple(sites))
            return CandidateStage("site", sites[cast(str, building_type)])
        if kind == "subsidize" and self._subsidy is not None:
            if "settlement_id" not in self._pending:
                return CandidateStage("settlement_id", tuple(self._subsidy["settlement_ids"]))
            return CandidateStage("gold", range(1, min(self._gold, self._subsidy["gold_max"]) + 1))
        if kind is not None:
            next_stage = self._extra_stage(kind)
            if self._reviewing_items:
                required = 2 if kind == "split_army" else 1
                return CandidateStage("more", ("done", "add") if len(next_stage.options) >= required else ("done",))
            return next_stage
        types = ["stop"]
        if self._subsidy is not None and self._gold:
            types.append("subsidize")
        if self._construction_sites():
            types.append("construct")
        return CandidateStage("type", (*types, *self._extra))

    def _extra_stage(self, kind: str) -> CandidateStage:
        step = len(self._pending) - 1
        params = self._extra[kind]
        name = params[0][step]["name"]
        domains = [row[step] for row in params if all(
            _contains(domain, self._pending[domain["name"]]) for domain in row[:step]
        )]
        excluded = self._used_items if kind in COMPOUND_FIELDS and name == COMPOUND_FIELDS[kind][1][0] else None
        return CandidateStage(name, _parameter_options(domains, excluded))

    def _construction_sites(self) -> dict[str, tuple[int, ...]]:
        sites_by_type = {}
        for group in self._groups:
            limit_group = group.get("limit_group")
            if limit_group is not None and self._limits[limit_group] == 0:
                continue
            sites = tuple(site for site in group["sites"] if site not in self._claimed)
            if sites:
                sites_by_type[group["building_type"]] = sites
        return sites_by_type

    def _parameters(self, kind: str) -> tuple[str, ...]:
        if kind in _BUILTIN_PARAMETERS:
            return _BUILTIN_PARAMETERS[kind]
        return tuple(domain["name"] for domain in self._extra[kind][0])

    def choose(self, value: CandidateValue) -> None:
        """Choose one value and resolve the action when all parameters are known."""
        stage = self.stage
        if stage is None:
            raise InvalidChoiceError("candidate packet is already finished")
        # bool is an int subclass, but a proposal response and a numeric ID are distinct choices.
        if type(value) is not type(stage.options[0]) or value not in stage.options:
            raise InvalidChoiceError(f"unavailable value for {stage.parameter}")
        if stage.parameter == "more":
            self._reviewing_items = False
            if value == "done":
                self._finish(cast(str, self._pending["type"]))
            return
        self._pending[stage.parameter] = value
        kind = cast(str, self._pending["type"])
        if kind == "stop":
            self._stopped = True
        elif len(self._pending) == len(self._parameters(kind)) + 1:
            if kind in COMPOUND_FIELDS:
                fields = COMPOUND_FIELDS[kind][1]
                item = {field: self._pending.pop(field) for field in fields}
                self._items.append(item)
                self._used_items.add(item[fields[0]])
                self._reviewing_items = True
            else:
                self._finish(kind)

    def _finish(self, kind: str) -> None:
        self._actions.append(self._resolve(kind))
        self._pending.clear()
        self._items.clear()
        self._used_items.clear()

    def _resolve(self, kind: str) -> Action:
        match kind:
            case "construct":
                return self._construct(cast(int, self._pending["site"]))
            case "subsidize":
                gold = cast(int, self._pending["gold"])
                self._gold -= gold
                return {**self._pending, "resources": {}}
            case "set_tax_rate":
                return {"type": kind, "rate": cast(int, self._pending["rate_percent"]) / 100}
            case "set_building_workers":
                building_id = cast(int, self._pending["building_id"])
                percent = cast(int, self._pending["productivity_percent"])
                workers = (self._max_workers[building_id] * percent + 50) // 100
                return {"type": kind, "building_id": building_id, "workers": workers}
            case "split_army":
                return {"type": kind, "army_id": self._pending["army_id"],
                        "units": [item["unit_index"] for item in self._items]}
            case "publish_market_offers" | "order_caravan":
                action = {"type": kind, "offers": self._items.copy()}
                if kind == "order_caravan":
                    action["receiver_id"] = self._pending["receiver_id"]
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
        if type(kind) is not str or (kind not in _BUILTIN_PARAMETERS and kind not in self._extra):
            raise InvalidChoiceError("unknown candidate selection type")
        parameters = self._parameters(kind)
        if self._stopped:
            raise InvalidChoiceError("no selection may follow STOP")
        if kind in COMPOUND_FIELDS and COMPOUND_FIELDS[kind][0] in selection:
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
        if kind in COMPOUND_FIELDS:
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
