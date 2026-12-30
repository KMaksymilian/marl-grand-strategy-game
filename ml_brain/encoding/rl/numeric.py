"""Policy-side projections of actor-visible data and conditional candidate domains."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import copysign, expm1, log1p
from struct import pack, unpack
from threading import Lock

from ml_brain.connection.contracts import CandidateValue, NationObservation, SettlementObservation
from ml_brain.policies.candidates import CandidateStage, InvalidChoiceError
from ml_brain.encoding.observations import CatalogCache


# Append only. Unlike a packet's local type order this head is shared across roles.
ACTION_TYPES = (
    "stop", "set_tax_rate", "subsidize", "enact_decree", "revoke_decree", "declare_war",
    "declare_embargo", "lift_embargo", "break_trade_agreement", "break_alliance",
    "propose_treaty", "respond_to_proposal", "recruit_units", "disband_army",
    "merge_armies", "split_army", "move_army", "construct", "upgrade", "cancel_project",
    "set_building_workers", "set_storage_order", "publish_market_offers",
    "clear_market_offers", "order_caravan", "demolish", "set_building_recipe",
)
_QUANTITIES = frozenset({
    "gold", "amount", "units", "workers", "price_per_unit", "rate_bits",
    "rate_percent", "productivity_percent",
})


def model_value(parameter: str, option: CandidateValue) -> CandidateValue | float:
    """Expose tax as a real fraction while retaining exact binary32 packet values."""
    if parameter == "rate_bits":
        return unpack(">f", pack(">I", option))[0]
    return option


def discretize(stage: CandidateStage, bins: int | None, *,
               strategy: str = "uniform", anchors: Iterable[int] = ()) -> CandidateStage:
    """Opt-in lossy grid. Never expand a large option range or quantize identifiers."""
    if strategy not in ("uniform", "log", "context"):
        raise ValueError("unknown discretization strategy")
    if bins is None:
        return stage
    if type(bins) is not int or not 2 <= bins <= 65536:
        raise ValueError("bins must be an integer between 2 and 65536")
    options = stage.options
    if stage.parameter not in _QUANTITIES or len(options) <= bins:
        return stage
    if stage.parameter == "rate_bits":
        # The v3 domain includes a separate -0.0. Use +0.0 for the zero grid point.
        grid = (unpack(">I", pack(">f", i / (bins - 1)))[0] for i in range(bins))
        selected = tuple(bits for bits in grid if bits in options)
        if selected:
            return CandidateStage(stage.parameter, selected)
    elif strategy != "uniform":
        # Index ranks, never iterate the domain. Reserve endpoints before anchors.
        last = len(options) - 1
        ranks = {0, last}
        if strategy == "context":
            for value in (1, *anchors):
                if len(ranks) == bins:
                    break
                if type(value) is int and value in options:
                    ranks.add(options.index(value))
        available = bins - len(ranks)
        for i in range(1, available + 1):
            ranks.add(round(expm1(log1p(last) * i / (available + 1))))
        # Fill rounding collisions with uniform ranks.
        for i in range(1, bins - 1):
            if len(ranks) == bins:
                break
            ranks.add(i * last // (bins - 1))
        ordered = sorted(ranks)
        slots = tuple(stage.slots[i] for i in ordered) if stage.slots else ()
        return CandidateStage(stage.parameter, tuple(options[i] for i in ordered), slots, stage.levels)
    # Evenly spaced ranks preserve both endpoints, including for disjoint domains.
    return CandidateStage(stage.parameter, tuple(
        options[i * (len(options) - 1) // (bins - 1)] for i in range(bins)
    ))


@dataclass(frozen=True)
class Head:
    """Sparse valid indices. Parameter heads use the current packet's local ordering."""

    stage: CandidateStage

    @property
    def valid_indices(self) -> tuple[int, ...] | range:
        if self.stage.parameter == "type":
            return tuple(ACTION_TYPES.index(kind) for kind in self.stage.options)
        return self.stage.slots or range(len(self.stage.options))

    @property
    def width(self) -> int:
        if self.stage.levels:
            return len(self.stage.levels)
        return len(ACTION_TYPES) if self.stage.parameter == "type" else len(self.stage.options)

    def mask(self, width: int | None = None) -> tuple[bool, ...]:
        """Dense masks for bounded heads only. Exact large domains stay sparse."""
        width = self.width if width is None else width
        if not self.width <= width <= 65536:
            raise ValueError("use valid_indices for large domains or provide sufficient padding")
        valid = self.valid_indices
        return tuple(i in valid for i in range(width))

    def local_index(self, index: int) -> int:
        if type(index) is not int or index not in self.valid_indices:
            raise InvalidChoiceError("masked head index")
        return self.valid_indices.index(index)

    def value(self, index: int) -> CandidateValue | float:
        return model_value(self.stage.parameter, self.stage.options[self.local_index(index)])


@dataclass(frozen=True)
class Selection:
    head: Head
    index: int

    @property
    def value(self) -> CandidateValue | float:
        return self.head.value(self.index)


def _scale(value: float) -> float:
    """Fixed signed log scale for counts up to u64, independent of other actors."""
    return copysign(log1p(abs(value)) / log1p(2**64 - 1), value)


@dataclass(frozen=True)
class Matrix:
    """Immutable rows with exact identifiers kept out of the continuous feature vector."""

    columns: tuple[str, ...]
    ids: tuple[int | str, ...]
    rows: tuple[tuple[float, ...], ...]

    @property
    def mask(self) -> tuple[bool, ...]:
        return (True,) * len(self.ids) + (False,) * (len(self.rows) - len(self.ids))

    def padded(self, size: int) -> "Matrix":
        missing = size - len(self.rows)
        if missing <= 0:
            return self
        return replace(self, rows=self.rows + ((0.0,) * len(self.columns),) * missing)


@dataclass(frozen=True)
class EncodedObservation:
    role: str
    entity_id: int
    turn: int
    catalog_version: str | None
    matrices: tuple[Matrix, ...]


def batch(observations: Iterable[EncodedObservation]) -> tuple[EncodedObservation, ...]:
    """Pad each entity family to the batch maximum in caller/environment order."""
    items = tuple(observations)
    widths = [max(len(m.rows) for m in group) for group in zip(*(o.matrices for o in items), strict=True)]
    return tuple(replace(o, matrices=tuple(
        m.padded(n) for m, n in zip(o.matrices, widths, strict=True)
    )) for o in items)


def _matrix(rows, key: str, *columns: str) -> Matrix:
    return Matrix(columns, tuple(r[key] for r in rows), tuple(
        tuple(_scale(r[c]) for c in columns) for r in rows
    ))


class Encoder:
    """Encode only public actor fields. Keep one immutable static matrix per encoder."""

    def __init__(self) -> None:
        self._catalogs = CatalogCache()
        self._lock = Lock()
        self._version = None
        self._blueprints = Matrix(("tier", "max_workers", "construction_turns"), (), ())

    def encode(self, observation: NationObservation | SettlementObservation) -> EncodedObservation:
        nation = "settlement_id" not in observation
        role = "nation" if nation else "settlement"
        version = None
        blueprints = Matrix(("tier", "max_workers", "construction_turns"), (), ())
        if not nation:
            with self._lock:
                catalog, observation = self._catalogs.split(observation)
                version = catalog.version
                if self._version != version:
                    self._blueprints = _matrix(catalog.rows, "building_type", *blueprints.columns)
                    self._version = version
                blueprints = self._blueprints

        actor = observation[f"{role}_id"]
        stock = observation.get("stock", {}) if nation else observation["inventory"]["stored"]
        needs = observation.get("needs_per_turn", {})
        resources = tuple(sorted(stock.keys() | needs.keys()))
        workforce = observation.get("workforce", {})
        tax = observation["tax_rate"] if nation else observation["nation"]["tax_rate"]
        summary = Matrix(
            ("turn", "gold", "population", "available", "requested", "tax_rate"),
            (actor,),
            ((
                _scale(observation["turn"]), _scale(observation["treasury" if nation else "gold"]),
                _scale(observation.get("population", 0)), _scale(workforce.get("available", 0)),
                _scale(workforce.get("requested", 0)), tax,
            ),),
        )
        inventory = Matrix(("stock", "needs"), resources, tuple(
            (_scale(stock.get(k, 0)), _scale(needs.get(k, 0))) for k in resources
        ))
        territory = observation.get("territory", ())
        sites = Matrix(("x", "y", "coastal", "buildable"), tuple(range(len(territory))), tuple(
            (_scale(t["position"]["x"]), _scale(t["position"]["y"]), float(t["coastal"]), float(t["buildable"]))
            for t in territory
        ))
        buildings = _matrix(observation.get("buildings", ()), "building_id", "max_workers", "requested_workers")
        settlements = _matrix(
            observation.get("settlements", ()), "settlement_id", "population", "gold", "free_capacity",
        )
        return EncodedObservation(role, actor, observation["turn"], version, (
            summary, inventory, sites, buildings, settlements, blueprints,
        ))
