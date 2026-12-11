"""Resolve actor-local, ordered candidate selections to canonical game actions."""

from copy import deepcopy
from dataclasses import dataclass
from typing import cast

from ..contracts import (
    Action, DecisionContext, JsonObject, NationCandidates, NationChoice, NationObservation,
    SettlementCandidates, SettlementObservation,
)


class InvalidChoiceError(ValueError):
    """The entire choice is unusable as a role decision."""


@dataclass(frozen=True)
class CandidateStage:
    """One parameter and its ordered values in the current packet context."""

    parameter: str
    options: tuple[str, ...] | tuple[int, ...] | range


_PARAMETERS = {
    "stop": (),
    "construct": ("building_type", "site"),
    "subsidize": ("settlement_id", "gold"),
}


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
        self._pending: dict[str, str | int] = {}
        self._actions: list[Action] = []
        self._claimed: set[int] = set()
        if context.role == "settlement":
            candidates = cast(SettlementCandidates, context.candidates)
            self._groups = deepcopy(candidates["construct"])
            self._limits = candidates["construction_limits"].copy()
            self._positions = tuple(
                tile["position"].copy() for tile in cast(SettlementObservation, observation)["territory"]
            )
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
        kind = self._pending.get("type")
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
        if self._subsidy is not None and self._gold:
            return CandidateStage("type", ("stop", "subsidize"))
        if self._construction_sites():
            return CandidateStage("type", ("stop", "construct"))
        return CandidateStage("type", ("stop",))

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

    def choose(self, value: str | int) -> None:
        """Choose one value and resolve the action when all parameters are known."""
        stage = self.stage
        if stage is None:
            raise InvalidChoiceError("candidate packet is already finished")
        if type(value) not in (int, str) or value not in stage.options:
            raise InvalidChoiceError(f"unavailable value for {stage.parameter}")
        self._pending[stage.parameter] = value
        if stage.parameter == "type" and value == "stop":
            self._stopped = True
        elif stage.parameter == "site":
            self._construct(cast(int, value))
        elif stage.parameter == "gold":
            self._subsidize(cast(int, value))

    def _construct(self, site: int) -> None:
        building_type = self._pending["building_type"]
        group = next(row for row in self._groups if row["building_type"] == building_type)
        limit_group = group.get("limit_group")
        if limit_group is not None:
            self._limits[limit_group] -= 1
        self._claimed.add(site)
        self._actions.append({
            "type": "construct", "building_type": building_type,
            "position": self._positions[site].copy(),
        })
        self._pending.clear()

    def _subsidize(self, gold: int) -> None:
        self._gold -= gold
        self._actions.append({
            "type": "subsidize", "settlement_id": self._pending["settlement_id"],
            "gold": gold, "resources": {},
        })
        self._pending.clear()

    def append(self, selection: JsonObject) -> None:
        """Apply one named selection using the same domain checks as numeric choices."""
        kind = selection.get("type") if type(selection) is dict else None
        if type(kind) is not str or kind not in _PARAMETERS:
            raise InvalidChoiceError("unknown candidate selection type")
        parameters = _PARAMETERS[kind]
        if selection.keys() != {"type", *parameters}:
            raise InvalidChoiceError(f"unexpected selection fields for {kind}")
        if self._stopped:
            raise InvalidChoiceError("no selection may follow STOP")
        if kind == "stop" and self.stage is None:
            self._stopped = True
            return
        self.choose(kind)
        for parameter in parameters:
            self.choose(selection[parameter])

    def choice(self) -> NationChoice:
        """Return only concrete actions, preserving their selection order."""
        if self._actions:
            return {"kind": "actions", "actions": self._actions.copy()}
        return {"kind": "abstain"}
