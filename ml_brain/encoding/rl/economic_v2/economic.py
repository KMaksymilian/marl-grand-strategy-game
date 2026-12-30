"""Decision-local channels for economic-context-v2. No simulation or reward logic."""
import json

from ml_brain.encoding.context import _snapshot, share
from ml_brain.encoding.economic_features import RESOURCES


def signed(x):
    return .5 + .5 * x / (1 + abs(x))


def totals(plan, resource=None):
    rows = plan["resources"].values()
    values = {k: sum(row[k] for row in rows) for k in (
        "feasible_output", "expected_production_consumption", "expected_balance",
        "expected_loss", "expected_unmet_needs")}
    focus = plan["resources"].get(resource, {})
    for key in ("expected_accepted_output", "expected_loss", "expected_end_stock"):
        values["resource."+key] = focus.get(key, 0)
    return dict(values, available_workers=plan["summary"]["available_workers"])


def extend(state, view):
    obs = _snapshot(state.observation)[0]
    projected = json.loads(state.projection) if state.projection else {}
    plan = projected.get("economic_forecast", obs.get("economic_forecast"))
    if not plan or plan["version"] != 1:
        raise ValueError("economic_v2 requires settlement forecast v1")
    rows, summary = plan["resources"], plan["summary"]
    group, pending = view["context"], view["pending"]
    fields = view["features"]
    for key in list(fields):
        if key.endswith(".local"):
            del fields[key]
    capacity = summary["capacity"]
    local = group != "site"
    fields.update(forecast_full=share(summary["expected_stored_total"], capacity) if local else 0.,
                  forecast_loss=share(summary["expected_loss"], capacity) if local else 0.,
                  spare=share(summary["available_workers"], summary["workforce"]) if local else 0.)
    needs = obs.get("needs_per_turn", {})
    for r in RESOURCES:
        row = rows.get(r, {}) if local else {}
        output = row.get("feasible_output", 0)
        fields["forecast."+r] = share(output, needs.get(r, 0) + capacity)
        fields["gap."+r] = share(row.get("expected_shortage", 0), needs.get(r, 0))
    base = totals(plan)
    alternatives = projected.get("variants", ())
    if alternatives and len(alternatives) != len(view["candidates"]):
        raise ValueError("forecast variant count mismatch")
    for i, candidate in enumerate(view["candidates"]):
        out = candidate["features"]
        params = {**pending, view["parameter"]: candidate["value"]}
        r = params.get("resource")
        row = rows.get(r, {})
        delivery = row.get("known_incoming_deliveries")
        output = row.get("feasible_output", 0)
        out.update(flow_known=float(bool(row)), output_share=share(output, capacity),
                   flow_cover=share(output, needs.get(r, 0)),
                   delivery_known=float(delivery is not None), delivery=share(delivery or 0, capacity),
                   loss_share=share(row.get("expected_loss", 0), output),
                   balance=signed(row.get("expected_balance", 0)))
        building = plan["buildings"].get(str(params.get("building_id")), {})
        required = building.get("required_inputs", {})
        available = building.get("available_inputs", {})
        out.update(staffed=share(building.get("allocated_workers", 0), building.get("max_workers", 0)),
                   inputs_available=share(sum(min(v, available.get(k, 0)) for k, v in required.items()),
                                          sum(required.values())),
                   inputs_required=float(bool(required)))
        variant = alternatives[i] if alternatives else None
        reference = totals(plan, r) if variant and group == "storage" and r else base
        values = variant or reference
        out["delta_known"] = float(bool(variant))
        for key in base:
            out["delta."+key] = signed(values[key] - reference[key])
    from ml_brain.policies import sites, trade
    sites.extend(obs, state, view)
    trade.extend(dict(obs, economic_forecast=plan), state, view)
