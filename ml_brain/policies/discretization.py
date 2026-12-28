"""Actor-local V3 policy domains. Only CandidatePacket emits commands."""

from copy import deepcopy
from dataclasses import dataclass
from struct import pack, unpack

from .candidates import CandidatePacket, CandidateStage, InvalidChoiceError
from .numeric import discretize
from .profiles import STORAGE_DESCRIPTIONS, rank_sites, storage_orders
from .space import PolicySpace

WORKFORCE_PERCENTAGES = (0, 20, 40, 60, 80, 100)
TAX_PERCENTAGES = (0, 10, 20, 30, 40, 50)
TAX_RATES = tuple(p / 100 for p in TAX_PERCENTAGES)
TAX_BITS = tuple(unpack(">I", pack(">f", rate))[0] for rate in TAX_RATES)
QUANTITY_PERCENTAGES = (10, 20, 40, 60, 80, 100)
OPTIONAL_QUANTITY_PERCENTAGES = (0, *QUANTITY_PERCENTAGES)
TRADE_PRICE_LEVELS = (1, 2, 3, 5, 8, 13, 20, 32, 50, 80, 100)
TRADE = ("order_caravan", "publish_market_offers")


def _grid(name, levels, values, domain):
    slots = {}
    for i, value in enumerate(values):
        if value in domain:
            slots.setdefault(value, i)
    return CandidateStage(name, tuple(slots), tuple(slots.values()), levels)


def quantity(stage, maximum, levels=QUANTITY_PERCENTAGES, cap=None):
    """Integer half-up. Retain the first slot when levels coincide."""
    minimum = int(0 not in stage.options)
    values = (max(minimum, (maximum * p + 50) // 100) if p else 0 for p in levels)
    if cap is not None:
        values = (v if v <= cap else -1 for v in values)
    return _grid(stage.parameter, levels, values, stage.options)


def _values(domain):
    if "values" in domain:
        return domain["values"]
    return range(domain["min"], domain["max"] + 1)


def _budget(obs, actions, kind, items):
    """Replace standing quotes on publication. Only caravans reserve against them."""
    stock = obs["inventory"].get("stored", {}).copy()
    gold = obs.get("gold", 0)
    market = obs.get("trade", {}).get("market_offers", ())
    market_claimed = False
    reserved = list(items)
    for action in actions:
        if action["type"] == "order_caravan":
            reserved.extend(action["offers"])
        elif not market_claimed and action["type"] in ("publish_market_offers", "clear_market_offers"):
            # Only the first successful market edit can claim this target.
            market_claimed = True
            market = action.get("offers", ())
    if kind == "order_caravan":
        limits = obs.get("trade", {}).get("limits")
        if limits:
            remaining = limits["open_offer_units"]
            for offer in market[:limits["offer_slots"]]:
                units = min(offer["units"], remaining)
                reserved.append(dict(offer, units=units))
                remaining -= units
        else:
            reserved.extend(market)
    for offer in reserved:
        resource = offer["resource"]
        if offer["side"] == "buy":
            gold -= offer["units"] * offer["price_per_unit"]
        else:
            stock[resource] = stock.get(resource, 0) - offer["units"]
    return gold, stock


def training_domains(profile, bins):
    space = PolicySpace(version="economic-v2", single_offer=False, storage=False) if profile == "economic_v2" else None
    return DomainConfig(bins, space=space)


def policy_packet(observation, context, space=None, bins=None):
    packet = CandidatePacket(observation, context)
    if space is None:
        return packet
    if bins is not None or not isinstance(space, PolicySpace) or context.decision_contract_version != 3:
        raise ValueError("PolicySpace requires V3 without bins")
    return PolicyPacket(packet, observation, context.candidates.get("actions", {}), space)


@dataclass(frozen=True)
class DomainConfig:
    bins: int = 16
    strategy: str = "context"
    space: PolicySpace | None = None

    def __post_init__(self):
        if type(self.bins) is not int or not 2 <= self.bins <= 65536:
            raise ValueError("bins must be an integer between 2 and 65536")
        if self.strategy not in ("uniform", "log", "context"):
            raise ValueError("unknown discretization strategy")

    def project(self, packet, observation):
        return self.project_stage(packet.stage, packet, observation)

    def project_stage(self, stage, packet, observation):
        raw = getattr(packet, "raw", packet)
        anchors = ()
        if self.strategy == "context":
            funds = observation.get("gold", observation.get("treasury", 0))
            if stage.parameter == "price_per_unit":
                units = raw.pending.get("units", 1)
                anchors = (*TRADE_PRICE_LEVELS, funds // max(units, 1))
            elif stage.parameter in ("units", "amount"):
                key = raw.pending.get("resource")
                stock = observation.get("inventory", {}).get("stored", {}).get(key, 0)
                remaining, materials = raw.nation_budget()
                if remaining is not None:
                    stock = dict(materials).get(key, 0)
                need = observation.get("needs_per_turn", {}).get(key, 0)
                anchors = (stock, need, max(0, need - stock))
            elif stage.parameter == "gold":
                remaining, _ = raw.nation_budget()
                if remaining is not None:
                    funds = remaining
                anchors = (funds, funds // 2, funds // 10)
            elif stage.parameter == "workers":
                anchors = (observation.get("workforce", {}).get("available", 0),)
        projected = discretize(stage, self.bins, strategy=self.strategy, anchors=anchors)
        if stage.slots and not projected.slots:
            slots = tuple(stage.slots[stage.options.index(value)] for value in projected.options)
            return CandidateStage(stage.parameter, projected.options, slots, stage.levels)
        return projected


class PolicyPacket:
    """A filtered view, delegating every concrete transition to the V3 cursor."""

    def __init__(self, packet, obs, rows, space):
        self.raw = packet
        self.obs = obs
        self.rows = rows
        self.space = space
        self._orders = None
        self._stage = None

    def __deepcopy__(self, memo):
        # Lookahead mutates only the cursor. The actor snapshot is read-only.
        branch = PolicyPacket(deepcopy(self.raw, memo), self.obs, self.rows, self.space)
        branch._orders = self._orders
        branch._stage = self._stage
        return branch

    def refresh_plan(self, context, forecast):
        if (self.space.version == "economic-v2" and forecast and context.role == "settlement"
                and self.raw.stage and self.raw.stage.parameter == "type"):
            result = forecast(context.turn, context.entity_id, self.choice()["actions"], [])
            self.obs = dict(self.obs, economic_forecast=result["economic_forecast"])
            self._stage = None
            return result
        return None

    def trade_child(self, value):
        """Look ahead one field without copying the province or the whole catalog."""
        branch = PolicyPacket(self.raw._trade_prefix(), self.obs, self.rows, self.space)
        branch._stage = self.stage
        branch.choose(value)
        return branch.stage

    def choice(self):
        return self.raw.choice()

    def _workers(self, building, domain):
        buildings = self.obs["buildings"]
        requested = {b["building_id"]: b.get("requested_workers", 0) for b in buildings}
        workforce = self.obs["workforce"]
        spare = workforce["available"] - workforce.get("requested", sum(requested.values()))
        claimed = set()
        for action in self.choice().get("actions", ()):
            if action["type"] in ("demolish", "set_building_workers"):
                if action["building_id"] in claimed:
                    continue
                claimed.add(action["building_id"])
                target = action["building_id"]
                spare += requested[target] - action.get("workers", 0)
                requested[target] = action.get("workers", 0)
        maximum = next(b["max_workers"] for b in buildings if b["building_id"] == building)
        return quantity(domain, maximum, WORKFORCE_PERCENTAGES, max(0, spare + requested[building]))

    def _recruit(self, stage, pending):
        # Opening rows expose equipment-limited maxima, not per-unit costs.
        used = {}
        for action in self.choice().get("actions", ()):
            if action["type"] == "recruit_units":
                key = action["settlement_id"], action["unit"]
                used[key] = used.get(key, 0) + action["units"]
        rows = self.rows["recruit_units"]
        for_id = {}
        for settlement, _, units in rows:
            for actor in _values(settlement):
                for_id[actor] = max(for_id.get(actor, 0), _values(units)[-1])
        for (actor, _), n in used.items():
            for_id[actor] -= n
        valid = set()
        for settlement, unit, units in rows:
            for actor in _values(settlement):
                if actor != pending.get("settlement_id", actor):
                    continue
                for name in _values(unit):
                    if name != pending.get("unit", name):
                        continue
                    domain = _values(units)
                    maximum = min(for_id[actor], domain[-1] - used.get((actor, name), 0))
                    choices = quantity(CandidateStage("units", domain), maximum, cap=maximum)
                    if choices.options:
                        if stage.parameter == "units":
                            return choices
                        valid.add(actor if stage.parameter == "settlement_id" else name)
        return CandidateStage(stage.parameter, tuple(v for v in stage.options if v in valid))

    def _trade(self, kind, pending, parameter):
        """Prune prefixes using bounded price levels and row-local volume bounds."""
        items = self.raw.items if pending else ()
        used = {item["resource"] for item in items}
        gold, stock = _budget(self.obs, self.choice().get("actions", ()), kind, items)
        economic = self.space.version == "economic-v2"
        if economic:
            from .trade import quotes, snapshots
            markets = snapshots(self.obs)
            levels = TRADE_PRICE_LEVELS
            if parameter == "price_per_unit":
                observed = quotes(markets, pending["resource"], pending["side"])
                levels = tuple(sorted(set(levels).union(p for p in observed if p > 0)))
        else:
            levels = TRADE_PRICE_LEVELS
        remaining = self.raw.remaining_trade_units(kind)
        valid = set()
        for row in self.rows[kind]:
            if not row:
                continue
            fields = {d["name"]: _values(d) for d in row}
            if any(k in fields and v not in fields[k] for k, v in pending.items()):
                continue
            prices = fields["price_per_unit"]
            if self.space.prices:
                prices = tuple(p for p in levels if p in prices)
            if not prices:
                continue
            for resource in fields["resource"]:
                if resource in used or resource != pending.get("resource", resource):
                    continue
                for side in fields["side"]:
                    if side != pending.get("side", side):
                        continue
                    buy = side == "buy"
                    domain = fields["units"]
                    maximum = domain[-1] if remaining is None else min(remaining, domain[-1])
                    floor = int(buy and kind == "order_caravan" and self.space.single_offer)
                    if prices[-1] < floor:
                        continue
                    available = gold // max(1, prices[0]) if buy else stock.get(resource, 0)
                    maximum = min(maximum, available)
                    if maximum < domain[0]:
                        continue
                    if parameter == "price_per_unit":
                        limit = gold // pending["units"] if buy else prices[-1]
                        if self.space.prices:
                            valid.update(p for p in prices if p <= limit)
                        else:
                            raw = self.raw.stage.options
                            if isinstance(raw, range):
                                low = max(floor, raw.start, prices[0])
                                high = min(raw.stop, limit + 1, prices[-1] + 1)
                                return CandidateStage(parameter, range(low, high))
                            return CandidateStage(parameter, tuple(p for p in raw if floor <= p <= limit))
                    elif parameter == "units":
                        if self.space.quantities:
                            grid = quantity(CandidateStage(parameter, domain), maximum)
                            if economic:
                                row = (self.obs.get("economic_forecast") or {}).get("resources", {}).get(resource, {})
                                anchors = {row.get(k, 0) for k in ("expected_shortage", "expected_surplus")}
                                anchors.update(m["offers"][resource]["units"] for m in markets.values()
                                               if resource in m["offers"] and m["offers"][resource]["side"] != side)
                                return CandidateStage(parameter, tuple(sorted(set(grid.options).union(
                                    v for v in anchors if v in domain and v <= maximum))))
                            return grid
                        return CandidateStage(parameter, domain[:maximum - domain[0] + 1])
                    elif parameter == "opportunity":
                        valid.update((receiver, resource, side) for receiver in fields["receiver_id"])
                    elif parameter == "receiver_id":
                        valid.update(fields["receiver_id"])
                    elif parameter in ("resource", "side"):
                        valid.add(resource if parameter == "resource" else side)
                    else:
                        return True
        if parameter == "price_per_unit":
            return _grid(parameter, levels, levels, valid)
        return valid

    def _opportunities(self):
        from .trade import opportunities
        legal = self._trade("order_caravan", {}, "opportunity")
        return opportunities(self.obs, legal, self.space.trade_limit)

    def _available(self, kind):
        if self.space.version == "economic-v2" and kind == "order_caravan":
            return bool(self._opportunities())
        if kind in TRADE and self._restrict_trade:
            return bool(self._trade(kind, {}, "type"))
        if kind == "set_tax_rate":
            return any(bits in _values(row[0]) for row in self.rows[kind] for bits in TAX_BITS)
        if self.space.quantities and kind == "recruit_units":
            first = tuple(v for row in self.rows[kind] for v in _values(row[0]))
            return bool(self._recruit(CandidateStage("settlement_id", first), {}).options)
        return True

    @property
    def _restrict_trade(self):
        return self.space.quantities or self.space.prices or self.space.single_offer

    @property
    def stage(self):
        if self._stage is None:
            self._stage = self._project()
            if self._stage is not None and not self._stage.options:
                raise InvalidChoiceError(f"empty policy domain for {self._stage.parameter}")
        return self._stage

    def _project(self):
        stage = self.raw.stage
        if stage is None:
            return None
        name, domain = stage.parameter, stage.options
        pending = self.raw.pending
        kind = pending.get("type")
        if name == "type":
            return CandidateStage(name, tuple(k for k in domain if self._available(k)))
        if kind == "set_storage_order" and self.space.storage:
            materials = self.rows[kind][0]
            self._orders = storage_orders(self.obs, _values(materials[0]) if materials else ())
            unique = {}
            for strategy, order in self._orders.items():
                unique.setdefault(order, strategy)
            ids = tuple(STORAGE_DESCRIPTIONS)
            return _grid("storage_strategy", ids, ids, unique.values())
        if self.space.version == "economic-v2":
            if name == "receiver_id" and kind == "order_caravan":
                return CandidateStage("opportunity", self._opportunities())
            if kind == "construct" and name == "site":
                from .sites import rank
                return CandidateStage(name, rank(self.obs, pending["building_type"], domain, self.space.top_k,
                                                 self.raw._construction_sites()))
        if kind == "construct" and name == "site" and self.space.top_k is not None:
            return CandidateStage(name, rank_sites(self.obs, pending["building_type"], domain, self.space.top_k))
        if kind in TRADE and self._restrict_trade:
            if name == "more":
                if "add" in domain and not self._trade(kind, pending, name):
                    return CandidateStage(name, tuple(v for v in domain if v != "add"))
                return stage
            result = self._trade(kind, pending, name)
            if isinstance(result, CandidateStage):
                return result
            return CandidateStage(name, tuple(v for v in domain if v in result))
        if name == "rate_bits":
            return _grid(name, TAX_PERCENTAGES, TAX_BITS, domain)
        if self.space.quantities:
            if name == "workers":
                return self._workers(pending["building_id"], stage)
            if kind == "recruit_units":
                return self._recruit(stage, pending)
            if name in ("gold", "amount"):
                levels = OPTIONAL_QUANTITY_PERCENTAGES if name == "gold" else QUANTITY_PERCENTAGES
                return quantity(stage, domain[-1], levels)
        return stage

    def choose(self, value):
        stage = self.stage
        if stage is None or value not in stage.options:
            raise InvalidChoiceError("masked policy selection")
        self._stage = None
        if stage.parameter == "opportunity":
            import json
            receiver, resource, side = json.loads(value)
            for field in (receiver, "add", resource, side):
                self.raw.choose(field)
            return
        if stage.parameter == "storage_strategy":
            for resource in self._orders[value]:
                self.raw.choose("add")
                self.raw.choose(resource)
            self.raw.choose("done")
            return
        self.raw.choose(value)
        if self.space.single_offer and self.raw.pending.get("type") in TRADE:
            if self.raw.stage.parameter == "more":
                self.raw.choose("done" if self.raw.items else "add")
