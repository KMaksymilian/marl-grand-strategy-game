"""Local site descriptors. Only the V3 cursor defines legal construction sites."""
from collections import Counter
import json

from .encoding.dynamic import _bits, _code
from .numeric import _scale
from .profiles import _BIOMES

_BIOME_NAMES = tuple(sorted({b for row in _BIOMES.values() for b in row.values()}))


def describe(obs, building_type, legal, alternatives=None):
    """Approximate full-staff yield before modifiers, rounding and input constraints."""
    sites = tuple(dict.fromkeys(legal))
    types = {b["building_type"]: b for b in obs["building_types"]}
    bp = types[building_type]
    terrain = obs["territory"]
    recipes = bp.get("recipes", ())
    units = max((sum(r["outputs"].values()) for r in recipes), default=0)
    deposits = Counter(tile.get("deposit") for tile in terrain if tile.get("buildable"))
    coasts = sum(bool(t.get("coastal")) for t in terrain if t.get("buildable"))
    uses = {}
    if alternatives is not None:
        for kind, allowed in alternatives.items():
            if kind == building_type:
                continue
            other = types.get(kind, {})
            if other.get("required_deposit") or other.get("requires_coast"):
                for site in allowed:
                    uses.setdefault(site, []).append(len(allowed))
    data = {}
    for site in sites:
        tile = terrain[site]
        biome = _BIOMES.get(tile.get("elevation"), {}).get(tile.get("moisture"))
        efficiency = (bp.get("biome_efficiencies") or {}).get(biome, 100) / 100
        access = tile.get("access_efficiency")
        productivity = efficiency * (1 if access is None else access) if units else 0.
        deposit = tile.get("deposit")
        coast = bool(tile.get("coastal"))
        rarity = 1 / max(1, deposits[deposit]) if deposit else 0.
        coastal = 1 / max(1, coasts) if coast else 0.
        other = min(uses.get(site, ()), default=0)
        data[site] = dict(
            productive=float(bool(units)), biome_efficiency=efficiency if units else 0.,
            access_known=float(access is not None), access=access or 0.,
            travel_known=float(tile.get("travel_cost") is not None),
            travel=_scale(tile.get("travel_cost") or 0),
            productivity=productivity, output=_scale(units * productivity),
            alternatives=_scale(len(sites)-1),
            has_deposit=float(bool(deposit)), deposit_rarity=rarity, coast_rarity=coastal,
            other_known=float(alternatives is not None), other_uses=_scale(len(uses.get(site, ()))),
            other_alternatives=_scale(max(0, other-1)), unique=float(other == 1),
            opportunity=max(rarity, coastal, 1 / other if other else 0.),
        )
        # Prevent averaging adjacent access bands into an ART box too wide to reuse.
        _bits(data[site], "access_band", round(20 * access) if units and access is not None else 0, 5)
        _bits(data[site], "biome", _code(_BIOME_NAMES, biome), 4)
    counts = Counter(v["productivity"] for v in data.values())
    ranks = {}
    # Dense ranks keep the descriptor stable when a larger map adds ties.
    for index, value in enumerate(sorted(counts, reverse=True)):
        ranks[value] = index / max(1, len(counts)-1)
    best = max(counts, default=0)
    for row in data.values():
        row["relative"] = row["productivity"] / best if best else 0.
        row["rank"] = ranks[row["productivity"]]
    return data


def rank(obs, building_type, domain, k, alternatives=None):
    """Deterministic diversity slot maximizes distance to retained descriptors."""
    if k is not None and (type(k) is not int or k < 1):
        raise ValueError("invalid site limit")
    data = describe(obs, building_type, domain, alternatives)
    if not data:
        return ()

    def key(i):
        d = data[i]
        position = obs["territory"][i].get("position", {})
        return (-d["productivity"], d["opportunity"], -d["access"], d["travel"],
                tuple(d.values()), position.get("x"), position.get("y"), i)

    ordered = sorted(data, key=key)
    if k is None or len(data) <= k:
        return tuple(ordered)
    selected = ordered[:4]
    selected.extend([i for i in ordered if i not in selected and not data[i]["opportunity"]][:2])
    if len(selected) < min(k, len(data)):
        selected.append(min((i for i in ordered if i not in selected),
                            key=lambda i: (-data[i]["access"], data[i]["travel"], key(i))))
    if len(selected) < min(k, len(data)):
        def diversity(i):
            return min(sum(abs(data[i][f]-data[j][f]) for f in data[i]) for j in selected)
        selected.append(max((i for i in ordered if i not in selected), key=diversity))
    return tuple(dict.fromkeys(selected + ordered))[:k]


_EMPTY = dict.fromkeys(describe(
    {"building_types": [{"building_type": ""}], "territory": [{}]}, "", [0])[0], 0.)


def extend(obs, state, view):
    data = {}
    groups = {}
    if view["parameter"] in ("site", "building_type"):
        claimed = [json.loads(c)["position"] for c in state.commands if json.loads(c)["type"] == "construct"]
        for group in json.loads(state.candidates).get("construct", ()):
            groups[group["building_type"]] = tuple(
                i for i in group["sites"] if obs["territory"][i].get("position") not in claimed)
        if view["parameter"] == "site":
            kind = view["pending"]["building_type"]
            legal = groups.get(kind, state.head.stage.options)
            data = describe(obs, kind, legal, groups)
    for c in view["candidates"]:
        features = c["features"]
        features.update(("site."+key, v) for key, v in data.get(c["value"], _EMPTY).items())
        features["site.available"] = _scale(len(groups.get(c["value"], ())))
