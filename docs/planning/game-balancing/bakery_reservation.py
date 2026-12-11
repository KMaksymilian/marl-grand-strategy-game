"""Replay seed 1504 and isolate construction-site reservation from ranking changes."""

import argparse
from collections import Counter
from itertools import permutations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest

from .commute_ranking import trace_episode


class Reservation:
    def __init__(self, protect_plantation):
        self.protect_plantation = protect_plantation
        self.sites = {}

    def observe_choice(self, observation, choice, turn):
        if turn != 0:
            return
        if choice is None or choice.action["building_type"] != "logging_camp":
            raise ValueError("the opening must begin with the unmodified logging camp choice")
        logging = policies._position(choice.action)
        sites = [tile for tile in observation["territory"] if tile["buildable"]
                 and tile.get("commute_multiplier", 0) > 0 and policies._position(tile) != logging]
        deposits = {tile.get("deposit") for tile in observation["territory"] if tile["elevation"] != "ocean"}
        blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
        options = []
        for farm, oven in permutations(sites, 2):
            plantation = policies._best_site([farm], blueprints["plantation"], deposits, None)
            bakery = policies._best_site([oven], blueprints["bakery"], deposits, None)
            if plantation and bakery:
                options.append((plantation[1], bakery[1], policies._position(farm), policies._position(oven)))
        _, _, farm, oven = max(options, key=lambda pair: pair[:2])
        self.sites[observation["settlement_id"]] = {"logging_camp": logging, "plantation": farm, "bakery": oven}

    def site_query(self, observation):
        best_site = policies._best_site
        plans = self.sites.get(observation["settlement_id"], {})
        protected = {plans["bakery"]: "bakery"} if plans else {}
        if plans and self.protect_plantation:
            protected[plans["plantation"]] = "plantation"

        def reserve_sites(sites, blueprint, deposits, locations):
            kind = blueprint["building_type"]
            free = [tile for tile in sites if protected.get(policies._position(tile), kind) == kind]
            return best_site(free, blueprint, deposits, locations)

        return reserve_sites


MATERIALS = ("Wood", "Grain", "Bread", "Beer")
KINDS = ("logging_camp", "plantation", "bakery", "brewery")


def turn_rows(record):
    result = record.result
    subsidies = {}
    for decision in result.nation_decisions:
        for received in decision.results:
            effect = received["outcome"].get("effect", {})
            if effect.get("effect") == "subsidy_delivered":
                subsidies.setdefault(effect["settlement_id"], Counter()).update(effect["delivered"])
    for actor, closing in result.state.settlement_observations.items():
        opening = record.intent.opening.settlement_observations[actor]
        report = closing["last_turn"]
        request = next((d.actions for d in record.intent.request.settlement_decisions
                        if d.settlement_id == actor), ())
        decision = next((d.results for d in result.settlement_decisions if d.settlement_id == actor), ())
        actions = [request[r["index"]] for r in decision if r["outcome"]["status"] == "applied"
                   and r["kind"] in ("construct", "set_building_workers")]
        yield {
            "turn": result.state.turn,
            "province": closing["province_id"],
            "population_before": opening["population"],
            "population_after": closing["population"],
            "needs": opening["needs_per_turn"],
            "buildings": [{key: building[key] for key in (
                "building_type", "building_id", "position", "requested_workers", "current_workers",
                "location_productivity",
            )} for building in closing["buildings"] if building["building_type"] in KINDS],
            "actions": actions,
            "materials": {material: {
                "opening": opening["inventory"]["stored"].get(material, 0),
                "closing": closing["inventory"]["stored"].get(material, 0),
                **{field: report[field].get(material, 0) for field in (
                    "population_consumed", "production_consumed", "produced", "production_tax",
                    "trade_received", "trade_reserved", "lost",
                )},
                "subsidy": subsidies.get(actor, {}).get(material, 0),
            } for material in MATERIALS},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--modes", nargs="+", default=("baseline", "prior-ranking", "reserve"),
                        choices=("baseline", "prior-ranking", "reserve", "reserve-chain"))
    args = parser.parse_args()
    root = Path.cwd()
    source = root / "scenarios/game-balancing/generated.toml"
    saved = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    if saved["version"] != 1 or saved["source_rules"] != rules_digest(root):
        raise ValueError("the saved candidate does not match the baseline rules")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    episodes = []
    with TemporaryDirectory(dir=args.output.parent) as temp:
        temp = Path(temp)
        candidate = materialize_rules(root, temp / "candidate", saved["overrides"])
        fixed_basket = None
        for label, rules in (("base", root), ("candidate", candidate)):
            scenario = temp / f"{label}.toml"
            materialize_scenario(source, scenario, rules, turn_limit=500)
            for rotation in range(2):
                for mode in args.modes:
                    trace = []
                    reserve = Reservation(mode == "reserve-chain") if mode.startswith("reserve") else None
                    summary = trace_episode(
                        args.bridge, scenario, rules, 1504, rotation, mode == "prior-ranking",
                        reservation=reserve, on_turn=lambda record: trace.extend(turn_rows(record)),
                    )
                    if len(trace) != 1000 or {row["turn"] for row in trace} != set(range(1, 501)):
                        raise ValueError("expected 500 turns from each of the two settlements")
                    if fixed_basket is None:
                        fixed_basket = summary["fixed_basket"]
                    elif fixed_basket != summary["fixed_basket"]:
                        raise ValueError("the opening basket differs between runs")
                    episodes.append({
                        "mode": mode, "rules": label, "rotation": rotation, "seed": 1504,
                        "bridge": runner.digest_file(args.bridge), "reserved": reserve.sites if reserve else {},
                        **summary, "turns": trace,
                    })
                    print(f"{label} rotation {rotation}: {mode}, bread turns {summary['bread_turns']}", flush=True)
        runner.write_json(args.output, episodes)


if __name__ == "__main__":
    main()
