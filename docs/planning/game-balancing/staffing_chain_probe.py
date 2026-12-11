"""Measure food-chain throughput and route availability through the Rust bridge."""

import argparse
import json
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from ml_brain import DualRoleEnvironment
from ml_brain.balancing import runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest, write_toml
from ml_brain.contracts import SettlementDecision, TurnRequest

from .bakery_study_metrics import CHAIN, _distinct, _productive_site, _territory


FOOD = ("Grain", "Bread")


def _step(environment, state, decisions=()):
    result = environment.step(TurnRequest(state.turn, (), decisions))
    for decision in result.settlement_decisions:
        for action in decision.results:
            if action["outcome"]["status"] != "applied":
                raise ValueError(f"turn {state.turn + 1}, settlement {decision.settlement_id}: {action}")
    return result.state


def _building(identifier, kind, x, y):
    return {"id": identifier, "blueprint": kind, "position": {"x": x, "y": y}, "workers": 25}


def _controlled_scenario(path, rules, moisture, *, split=False):
    seats = [
        {"province": 0, "capital": {"x": 1, "y": 1}, "gold": 40000, "start": {
            "population": 108, "warehouse_capacity_display_units": 2700,
            "materials_display_units": {"wood": 1300, "grain": 250, "bread": 110, "beer": 300},
        }, "buildings": [_building(1, "plantation", 1, 0), _building(2, "bakery", 2, 1)]},
    ]
    columns = [0, 0, 0, 0, 1, 1, 1, 1]
    seats.append({**seats[0], "province": 1, "capital": {"x": 5, "y": 1}, "buildings": []})
    if split:
        for seat in seats:
            seat["gold"] = 500000
            seat["start"] = {
                **seat["start"], "materials_display_units": {"wood": 1300, "beer": 300},
            }
        seats[0]["buildings"] = [
            _building(1, "plantation", 1, 0), _building(2, "plantation", 2, 1),
            _building(3, "plantation", 1, 2),
        ]
        seats[1]["buildings"] = [_building(1, "bakery", 5, 0), _building(2, "bakery", 6, 1)]
    write_toml(path, {
        "seed": 2026, "turn_limit": 40,
        "rules_directory": rules.resolve().as_posix(), "settlements": seats,
        "map": {"kind": "authored", "province_rows": [columns] * 3, "elevation": 0.5,
                "moisture": moisture},
    })
    return path


def _offer(material, side, units):
    return {"resource": material, "side": side, "units": units, "price_per_unit": 1}


def _exchange(observations, grain_reserve):
    grower, baker = observations.values()
    grain = min(30000, max(0, grower["inventory"]["stored"].get("Grain", 0) - grain_reserve))
    bread = min(10000, max(0, baker["inventory"]["stored"].get("Bread", 0) - 3500))
    market, caravan = [], []
    if grain:
        market.append(_offer("Grain", "sell", grain))
        caravan.append(_offer("Grain", "buy", grain))
    if bread:
        market.append(_offer("Bread", "buy", bread))
        caravan.append(_offer("Bread", "sell", bread))
    if not caravan or baker["trade"]["caravans_in_transit"]:
        return ()
    return (
        SettlementDecision(grower["settlement_id"], [
            {"type": "publish_market_offers", "offers": market},
        ]),
        SettlementDecision(baker["settlement_id"], [
            {"type": "order_caravan", "receiver_id": grower["settlement_id"], "offers": caravan},
        ]),
    )


def _local_balance(bridge, scenario, grain_reserve=None):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset()
        opening = state.settlement_observations
        rows = {actor: [] for actor in opening}
        remaining = {
            actor: {good: obs["inventory"]["stored"].get(good, 0) for good in FOOD}
            for actor, obs in opening.items()
        }
        while not state.episode_ended:
            previous = state.settlement_observations
            decisions = () if grain_reserve is None else _exchange(previous, grain_reserve)
            state = _step(environment, state, decisions)
            for actor, before in previous.items():
                after = state.settlement_observations[actor]
                report = after["last_turn"]
                flow = {}
                for good in FOOD:
                    values = {
                        field: report[field].get(good, 0)
                        for field in ("produced", "production_tax", "population_consumed",
                                      "production_consumed", "trade_received", "trade_reserved",
                                      "market_trade_units", "lost")
                    }
                    remaining[actor][good] = max(
                        0, remaining[actor][good] - values["population_consumed"]
                        - values["production_consumed"],
                    )
                    flow[good] = {
                        **values,
                        "demand": before["needs_per_turn"].get(good, 0),
                        "stored": after["inventory"]["stored"].get(good, 0),
                        "opening_fifo_remaining": remaining[actor][good],
                    }
                rows[actor].append({
                    "turn": state.turn, "population": before["population"],
                    "tax_rate": after["nation"]["tax_rate"], "flow": flow,
                    "staffing": {entry["building_id"]: entry["current_workers"] for entry in after["buildings"]},
                    "unfunded": report["unfunded_caravan_orders"],
                })
        return {"opening_buildings": {actor: obs["buildings"] for actor, obs in opening.items()},
                "turns": rows}


def _sites(observation):
    tiles, deposits = _territory(observation)
    blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
    return {
        kind: {
            position: match[1] for position, tile in tiles.items()
            if (match := _productive_site(tile, blueprints[kind], deposits))
        }
        for kind in CHAIN
    }


def _geometry(observation, grain_recipe, bread_recipe):
    sites = _sites(observation)
    return {
        "province": observation["province_id"],
        "productive_sites": {kind: len(positions) for kind, positions in sites.items()},
        "local_food_pair": next(_distinct({kind: sites[kind] for kind in ("plantation", "bakery")}), None),
        "local_chain": next(_distinct(sites), None),
        "grain_site_potential": sum(ceil(grain_recipe * efficiency) for efficiency in sites["plantation"].values()),
        "bread_site_potential": sum(ceil(bread_recipe * efficiency) for efficiency in sites["bakery"].values()),
    }


def _generated_specialization(bridge, scenario, scratch, seed, grower):
    with DualRoleEnvironment(bridge, scenario) as environment:
        opening = environment.reset(seed).settlement_observations
    with scenario.open("rb") as stream:
        document = tomllib.load(stream)
    document["seed"] = seed
    document["turn_limit"] = 40
    document["settlements"].sort(key=lambda seat: seat["province"] != grower)
    by_province = {obs["province_id"]: obs for obs in opening.values()}
    for seat, kind in zip(document["settlements"], ("plantation", "bakery"), strict=True):
        sites = _sites(by_province[seat["province"]])[kind]
        ranked = sorted(sites, key=lambda position: (-sites[position], position))[:3]
        seat["buildings"] = [_building(identifier, kind, *pos) for identifier, pos in enumerate(ranked, 1)]
        seat["gold"] = 500000
        materials = seat["start"]["materials_display_units"]
        materials.pop("grain")
        materials.pop("bread")
    destination = scratch / f"specialization-{seed}.toml"
    write_toml(destination, document)
    return _local_balance(bridge, destination, grain_reserve=6000)


def _route(bridge, scenario, seed, grain_recipe, bread_recipe):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset(seed)
        opening = state.settlement_observations
        seats = [_geometry(obs, grain_recipe, bread_recipe) for obs in opening.values()]
        grower, baker = opening.keys()
        order = SettlementDecision(baker, [
            {"type": "order_caravan", "receiver_id": grower, "offers": [_offer("Grain", "buy", 1000)]},
        ])
        stand = SettlementDecision(grower, [
            {"type": "publish_market_offers", "offers": [_offer("Grain", "sell", 1000)]},
        ])
        dispatched = 0
        in_transit = False
        traded = 0
        delivered = 0
        for _ in range(32):
            decisions = (stand, order) if state.turn == 0 else ()
            state = _step(environment, state, decisions)
            host, visitor = state.settlement_observations[grower], state.settlement_observations[baker]
            dispatched += visitor["last_turn"]["caravans_dispatched"]
            in_transit |= bool(visitor["trade"]["caravans_in_transit"])
            traded += host["last_turn"]["market_trade_units"].get("Grain", 0)
            delivered += visitor["last_turn"]["trade_received"].get("Grain", 0)
            if delivered or (dispatched and not visitor["trade"]["caravans_in_transit"]
                             and not visitor["trade"]["caravans_returning"]):
                break
        limits = opening[baker]["trade"]["limits"]
        return {"seed": seed, "settlements": seats, "dispatched": dispatched, "in_transit": in_transit,
                "traded": traded, "delivered": delivered, "turns_elapsed": state.turn, "limits": limits}


def _recipe_output(rules, kind, material):
    with (rules / "buildings.toml").open("rb") as stream:
        buildings = tomllib.load(stream)["buildings"]
    building = next(item for item in buildings if item["id"] == kind)
    return building["behaviors"][0]["recipes"][0]["outputs"][material] * 100


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--starts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    starts = json.loads(args.starts.read_text(encoding="utf-8"))
    seeds = sorted(set(starts["diagnosis"] + starts["holdout"]))
    data_dir = Path(__file__).parent
    root = Path.cwd()
    configuration = json.loads((data_dir / "configuration.json").read_text(encoding="utf-8"))
    if configuration["version"] != 1 or configuration["source_rules"] != rules_digest(root):
        raise ValueError("the saved candidate does not match the baseline rules")
    result = {}
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        for label, rules in (("base", root), ("candidate", candidate)):
            output = scratch / label
            output.mkdir()
            generated = materialize_scenario(
                root / "scenarios/game-balancing/generated.toml", output / "generated.toml", rules,
            )
            grain_recipe = _recipe_output(rules, "plantation", "grain")
            bread_recipe = _recipe_output(rules, "bakery", "bread")
            result[label] = {
                "rules_digest": rules_digest(rules),
                "controlled": {
                    kind: _local_balance(args.bridge, _controlled_scenario(
                        output / f"{kind}.toml", rules, moisture, split=split,
                    ), 10000 if split else None)
                    for kind, moisture, split in (
                        ("grassland", 0.45, False), ("forest", 0.55, False), ("split", 0.45, True),
                    )
                },
                "generated": [
                    _route(args.bridge, generated, seed, grain_recipe, bread_recipe)
                    for seed in seeds
                ],
                "generated_specialization": {
                    seed: _generated_specialization(args.bridge, generated, output, seed, grower)
                    for seed, grower in ((20027, 1), (20032, 3)) if seed in seeds
                },
            }
    runner.write_json(args.output / "chain.json", result)


if __name__ == "__main__":
    main()
