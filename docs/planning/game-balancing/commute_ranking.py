"""Trace exact siting decisions and optionally test a separate bread-chain ranking."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario


def trace_episode(bridge, scenario, rules, seed, rotation, prefer_chain):
    trace = []
    investment = policies.SettlementHeuristic.investment

    def record_choice(agent, observation, plan, reserve, context):
        ranked = None

        def watch(frame, event, selected):
            nonlocal ranked
            if event == "return" and selected is not None:
                data = frame.f_locals
                if data["counts"]["bakery"] or (not prefer_chain and selected.action["building_type"] == "bakery"):
                    return
                multiplier = {policies._position(tile): tile.get("commute_multiplier")
                              for tile in data["sites"]}
                bakery = data["blueprints"]["bakery"]
                sites = {
                    policies._position(tile): multiplier[policies._position(tile)]
                    for tile in data["sites"]
                    if (multiplier[policies._position(tile)] or 0) > 0
                    and policies._best_site([tile], bakery, data["deposits"], None) is not None
                }
                if prefer_chain and data["needs"].get("Grain") and data["needs"].get("Bread"):
                    target = "bakery" if data["counts"]["plantation"] else "plantation"
                    ranked = next((
                        candidate for candidate in data["affordable"]
                        if candidate.action["building_type"] == target
                        and (target == "bakery" or any(
                            site != policies._position(candidate.action) for site in sites
                        ))
                    ), None)
                    if ranked is not None and ranked != selected:
                        trace.append({
                            "turn": context.turn + 1,
                            "province": observation["province_id"],
                            "settlement": observation["settlement_id"],
                            "ranked_first": ranked.action,
                            "original_first": selected.action,
                        })
                        return
                winner_site = policies._position(selected.action)
                if winner_site not in sites:
                    return
                contender = next((candidate for candidate in data["candidates"]
                                  if candidate.action["building_type"] == "bakery"), None)
                same_site = contender is not None and policies._position(contender.action) == winner_site
                if len(sites) > 1 and not (same_site and contender in data["affordable"]):
                    return

                def summary(candidate):
                    return {
                        **candidate.action,
                        "multiplier": multiplier[policies._position(candidate.action)],
                        "score": candidate.score,
                        "bootstraps": candidate.bootstraps,
                        "can_supply": candidate.can_supply,
                        "affordable": candidate in data["affordable"],
                    }

                trace.append({
                    "turn": context.turn + 1,
                    "province": observation["province_id"],
                    "settlement": observation["settlement_id"],
                    "choice": summary(selected),
                    "bakery": summary(contender) if contender is not None else None,
                    "free_bakery_sites": [{"position": list(site), "multiplier": factor}
                                          for site, factor in sorted(sites.items())],
                    "stock": {material: data["stock"].get(material, 0)
                              for material in ("Grain", *bakery["construction_resources"])},
                    "bakery_cost": bakery["construction_resources"],
                    "bakery_cost_reserve": {material: reserve.get(material, 0)
                                            for material in bakery["construction_resources"]},
                    "grain_need": data["needs"].get("Grain", 0),
                    "workforce": data["workforce"],
                    "local_grain": data["local_inputs"].get("Grain", 0),
                    "grain_potential": data["potential"]["Grain"],
                })

        def on_call(frame, event, _):
            # Capture the candidate list once so the optional ranking uses the original eligibility checks.
            if event == "call" and frame.f_code is investment.__code__:
                frame.f_trace_lines = False
                return watch

        previous = sys.gettrace()
        sys.settrace(on_call)
        try:
            original = investment(agent, observation, plan, reserve, context)
            return ranked if ranked is not None else original
        finally:
            sys.settrace(previous)

    policies.SettlementHeuristic.investment = record_choice
    try:
        with DualRoleEnvironment(bridge, scenario) as environment:
            state = environment.reset(seed)
            if not any("commute_multiplier" in tile for obs in state.settlement_observations.values()
                       for tile in obs["territory"]):
                raise ValueError("build the bridge with the commute observation first")
            nations, settlements = policies.make_agents(rules, capital_positions=runner._capital_positions(
                scenario, state.settlement_observations))
            assignments = AssignmentPolicy(
                runner._seat_profiles(state.nation_observations, ("balanced", "diplomacy"), rotation),
                runner._seat_profiles(state.settlement_observations, ("balanced", "trade"), rotation),
                {"nation": "balanced", "settlement": "balanced"},
            )
            orchestrator = EpisodeOrchestrator(
                environment, assignments, nation_agents=nations, settlement_agents=settlements, policy_seed=17,
            )
            stats = runner._Statistics(state, assignments, None)
            bread_turns = {str(actor): 0 for actor in state.settlement_observations}
            first_bread = {}
            last_bread = {}
            while not state.episode_ended:
                previous = len(trace)
                episode_turn = orchestrator.run_turn(state)
                if episode_turn.result is None or any(choice.status not in {"submitted", "abstain"}
                                                     for choice in episode_turn.intent.choices):
                    raise RuntimeError(f"ranking trace failed on seed {seed}, turn {state.turn}")
                accepted = {
                    decision.settlement_id for decision in episode_turn.result.settlement_decisions
                    for action in decision.results
                    if action["kind"] == "construct" and action["outcome"]["status"] == "applied"
                }
                trace[previous:] = [event for event in trace[previous:] if event["settlement"] in accepted]
                stats.collect(episode_turn)
                state = episode_turn.result.state
                for actor, observation in state.settlement_observations.items():
                    if observation["last_turn"]["produced"].get("Bread", 0) > 0:
                        bread_turns[str(actor)] += 1
                        first_bread.setdefault(str(actor), state.turn)
                        last_bread[str(actor)] = state.turn
            metrics = stats.summary(state)
            return {
                "trace": trace, "bread_turns": bread_turns, "first_bread": first_bread, "last_bread": last_bread,
                **{name: metrics[name] for name in ("fulfillment", "longest_severe_shortage_turns", "population_ratio")},
                "totals": metrics["totals"],
                "final_population": {str(actor): obs["population"] for actor, obs in state.settlement_observations.items()},
            }
    finally:
        policies.SettlementHeuristic.investment = investment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seeds", nargs="+", type=int, default=[1504])
    parser.add_argument("--rules", nargs="+", choices=("base", "candidate"), default=["base", "candidate"])
    parser.add_argument("--rotations", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--turns", type=int, default=500)
    parser.add_argument("--prefer-chain", action="store_true", help="rerank eligible projects in a separate trial")
    args = parser.parse_args()
    root = Path.cwd()
    source = root / "scenarios/game-balancing/generated.toml"
    saved = json.loads((root / "docs/planning/game-balancing/configuration.json").read_text(encoding="utf-8"))
    episodes = []
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=args.output.parent) as temp:
        temp = Path(temp)
        candidate = materialize_rules(root, temp / "candidate", saved["overrides"])
        for label in args.rules:
            rules = {"base": root, "candidate": candidate}[label]
            scenario = temp / f"{label}.toml"
            materialize_scenario(source, scenario, rules, turn_limit=args.turns)
            for seed in args.seeds:
                for rotation in args.rotations:
                    episode = trace_episode(args.bridge.resolve(), scenario, rules, seed, rotation, args.prefer_chain)
                    episodes.append({"rules": label, "seed": seed, "rotation": rotation,
                                     "prefer_chain": args.prefer_chain, **episode})
                    runner.write_json(args.output, episodes)


if __name__ == "__main__":
    main()
