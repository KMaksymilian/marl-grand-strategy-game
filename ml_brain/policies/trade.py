"""Observable, direction-aware quote comparisons for economic-v2."""
import json

from ml_brain.encoding import dynamic
from ml_brain.encoding.rl.numeric import _scale


def snapshots(obs):
    """The Rust observation contains only actor-visible last sightings."""
    forbidden = {p["settlement_id"] for p in obs.get("trade_partners", ()) if not p["trade_allowed"]}
    return {m["market"]: m for m in obs.get("trade", {}).get("known_markets", ())
            if m["market"] not in forbidden}


def quotes(markets, resource, side):
    return [o["unit_price_limit"] for m in markets.values()
            if (o := m["offers"].get(resource)) and o["side"] != side]


def opportunities(obs, legal, limit):
    """Quota sampling with disjoint keys. IDs break only semantic ties."""
    markets = snapshots(obs)
    forecast = obs.get("economic_forecast") or {}
    rows = forecast.get("resources", {})
    forbidden = {p["settlement_id"] for p in obs.get("trade_partners", ()) if not p["trade_allowed"]}
    groups = [[] for _ in range(4)]
    for partner, resource, side in set(legal):
        if partner in forbidden:
            continue
        market = markets.get(partner)
        offer = market["offers"].get(resource) if market else None
        match = offer and offer["side"] != side
        buy = side == "buy"
        demand = rows.get(resource, {}).get("expected_shortage" if buy else "expected_surplus", 0)
        price = offer["unit_price_limit"] if match else 0
        units = offer["units"] if match else 0
        if buy and price:
            units = min(units, forecast.get("summary", {}).get("gold", obs.get("gold", 0)) // price)
        group = (0 if buy else 1) if demand and units else (2 if market else 3)
        age = obs["turn"] - market["observed_turn"] if market else 0
        key = (not match, -min(demand, units), -demand, age, price if buy else -price, -units,
               resource, side, partner)
        groups[group].append((key, (partner, resource, side)))
    chosen, spare = [], []
    for group, quota in zip(groups, (5, 4, 2, 1)):
        group.sort()
        chosen.extend(group[:quota])
        spare.extend(group[quota:])
    return tuple(json.dumps(item, separators=(",", ":")) for _, item in (chosen + sorted(spare))[:limit])


def ratio(x, y):
    return x / (x + y) if x + y else 0.


def features(obs, markets, params, slots=None, cargo=None):
    """A quote describes an observation, never guaranteed execution."""
    partner, resource, side = (params.get(k) for k in ("receiver_id", "resource", "side"))
    market = markets.get(partner)
    offer = market["offers"].get(resource) if market else None
    local = obs.get("trade", {})
    standing = next((o for o in local.get("market_offers", ()) if o["resource"] == resource), {})
    plan = obs.get("economic_forecast") or {}
    row = plan.get("resources", {}).get(resource, {})
    summary = plan.get("summary", {})
    gold = summary.get("gold", obs.get("gold", 0))
    stock = row.get("current_stock", obs.get("inventory", {}).get("stored", {}).get(resource, 0))
    available = row.get("available_stock", stock)
    free = max(0, summary.get("expected_end_capacity", summary.get("capacity", 0)) - summary.get("expected_stored_total", 0))
    shortage, surplus = row.get("expected_shortage", 0), row.get("expected_surplus", 0)
    supply = row.get("estimated_turns_of_supply")
    consumption = sum(row.get("expected_" + k + "_consumption", 0)
                      for k in ("population", "production", "project"))
    offered = offer["units"] if offer else 0
    limit = offer["unit_price_limit"] if offer else 0
    proposed = params.get("price_per_unit")
    volume = params.get("units", 0)
    buy = side == "buy"
    match = bool(offer and side and side != offer["side"])
    crossed = match and proposed is not None and (proposed >= limit if buy else proposed <= limit)
    # Conditional estimate only. Rust TradeBook::match_* settles and prorates.
    estimate = (limit + proposed) // 2 if crossed else 0
    prices = quotes(markets, resource, side) if side else []
    volumes = [o["units"] for m in markets.values()
               if (o := m["offers"].get(resource)) and o["side"] != side]
    better = sum((p < limit if buy else p > limit) for p in prices)
    affordable = gold // limit if limit and match and buy else 0
    out = dict(
        market_known=bool(market), offer_known=bool(offer), opposite=match, buy=buy,
        seller=bool(offer and offer["side"] == "sell"), units=_scale(offered), price=_scale(limit),
        age=_scale(max(0, obs["turn"]-market["observed_turn"])) if market else 0.,
        quote_count=_scale(len(prices)-int(match)), prices_known=bool(prices),
        relative_units=ratio(offered*len(volumes), sum(volumes)) if match else 0.,
        largest=bool(match and offered == max(volumes)),
        smallest=bool(match and offered == min(volumes)),
        relative=ratio(limit*len(prices), sum(prices)) if match else 0.,
        rank=better/max(1, len(prices)-1) if match else 0.,
        best=_scale((min if buy else max)(prices)) if prices else 0.,
        coverage=ratio(offered, shortage if buy else surplus) if match else 0.,
        affordable=_scale(affordable), funded=ratio(affordable, offered) if affordable else 0.,
        stock=_scale(stock), available=_scale(available), free=_scale(free), gold=_scale(gold),
        production=_scale(row.get("feasible_output", 0)), consumption=_scale(consumption),
        shortage=_scale(shortage), surplus=_scale(surplus), supply_known=supply is not None,
        supply=_scale(supply or 0), flow_known=bool(row),
        balance=.5 + .5*_scale(row.get("expected_balance", 0)),
        slots_known=slots is not None, slots=_scale(slots or 0), cargo_known=cargo is not None,
        cargo=_scale(cargo or 0), busy=_scale(local.get("caravans_in_transit", 0)),
        own=bool(standing), own_buy=standing.get("side") == "buy",
        own_price=_scale(standing.get("price_per_unit", 0)), own_units=_scale(standing.get("units", 0)),
        volume=ratio(volume, free if buy else stock) if volume else 0.,
        after_stock=_scale(stock+volume if buy else max(0, stock-volume)),
        at_limit=_scale((proposed or 0)*volume), crosses=estimate > 0,
        estimate=_scale(estimate), conditional=_scale(estimate*min(volume, offered)),
        allowed=partner is not None, direction_known=side is not None,
    )
    dynamic._bits(out, "material", dynamic._code(dynamic.RESOURCE, resource), 5)
    return {"trade."+k: float(v) for k, v in out.items()}


_EMPTY = dict.fromkeys(features({}, {}, {}), 0.)


def extend(obs, state, view):
    active = view["context"] == "trade"
    opportunity = view["parameter"] == "opportunity"
    if active:
        markets = snapshots(obs)
        raw = json.loads(state.candidates)
        shipments = [a for a in map(json.loads, state.commands) if a["type"] == "order_caravan"]
        slots = raw.get("caravan_slots")
        if slots is not None:
            slots = max(0, slots - len(shipments))
        rows = raw.get("actions", {}).get("order_caravan", ())
        cargo = next((d.get("max") for row in rows for d in row if d["name"] == "units"), None)
        if cargo is not None:
            cargo = max(0, cargo - sum(o["units"] for a in shipments for o in a["offers"]))
    for candidate in view["candidates"]:
        out = candidate["features"]
        out["trade.opportunity"] = float(opportunity)
        if not active:
            out.update(_EMPTY)
            continue
        params = dict(view["pending"])
        if opportunity:
            receiver, resource, side = json.loads(candidate["value"])
            params.update(receiver_id=receiver, resource=resource, side=side)
        else:
            params[view["parameter"]] = candidate["value"]
        out.update(features(obs, markets, params, slots, cargo))
