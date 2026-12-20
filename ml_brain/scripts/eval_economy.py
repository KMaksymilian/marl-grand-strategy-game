"""EVAL-01 train-only diagnosis; no engine rules or hidden policy inputs change.

The scripted settlement-18 witness uses sites found on training map 2114 by
resetting the bridge and building charcoal kilns at each legal position. This
is an existence proof, not a held-out strategy or generally applicable policy.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import fmean

from ..contracts import SettlementDecision, TurnRequest
from ..episodes.marl import bridge, seed_for
from ..episodes.reward import RewardCalculator
from ..episodes.td_metrics import summarize
from ..policies.candidates import CandidatePacket
from ..policies.economic import CHAIN, economy, plans as guarded
from ..policies.plans import Plan, RandomAgent, faction, plans

TRAIN_MAPS = (2114, 2118)


def _train_only(map_seed):
    if map_seed not in TRAIN_MAPS:
        raise ValueError("economic diagnosis is restricted to reference100 training maps")


def probe(binary, map_seed):
    """Probe location productivity via actual V3 builds on separate reset openings."""
    _train_only(map_seed)
    with bridge(binary, map_seed) as engine:
        state = engine.reset(2026)
        sites = {i: next(g["sites"] for g in state.decision_contract.settlements[i]["construct"]
                         if g["building_type"] == "charcoal_kiln") for i in state.settlement_observations}
        towns = {i: [] for i in sites}
        for start in range(0, max(map(len, sites.values())), 5):
            if start:
                state = engine.reset(2026)
            decisions = []
            for i, n in state.nation_observations.items():
                view = faction(state, i, sum(t["population"] for t in n["settlements"]))
                for context in view.contexts[1:]:
                    town = context.entity_id
                    packet = CandidatePacket(view.settlements[town], context)
                    for site in sites[town][start:start+5]:
                        packet.append(dict(type="construct", building_type="charcoal_kiln", site=site))
                    if actions := packet.choice().get("actions"):
                        decisions.append(SettlementDecision(town, tuple(actions)))
            response = engine.step(TurnRequest(state.turn, (), tuple(decisions)))
            for decision in response.settlement_decisions:
                if any(r["outcome"]["status"] == "rejected" for r in decision.results):
                    raise RuntimeError("rejected productivity probe")
            for i, observation in response.state.settlement_observations.items():
                towns[i].extend(dict(position=b["position"], productivity=b["location_productivity"])
                                for b in observation["buildings"])
        if any(len(towns[i]) != len(sites[i]) for i in sites):
            raise RuntimeError("incomplete site probe")
        return towns


def witness(town, context):
    """Training-map witness: recycle one productive site through three workshops."""
    packet = CandidatePacket(town, context)
    built = {b["building_type"]: b for b in town["buildings"]}
    stock = town["inventory"]["stored"]
    population = town["population"]

    def construct(kind, x, y):
        site = next(i for i, tile in enumerate(town["territory"]) if tile["position"] == {"x": x, "y": y})
        packet.append(dict(type="construct", building_type=kind, site=site))

    def workers(kind, count):
        b = built[kind]
        if b["requested_workers"] != count:
            packet.append(dict(type="set_building_workers", building_id=b["building_id"], workers=count))

    def replace(previous, successor):
        packet.append(dict(type="demolish", building_id=built[previous]["building_id"]))
        construct(successor, 13, 19)

    if town["turn"] == 0:
        construct("logging_camp", 14, 18)
        construct("sawmill", 13, 19)
        construct("plantation", 15, 17)
    else:
        if "logging_camp" in built:
            workers("logging_camp", min(40, population//2))
        if "plantation" in built:
            workers("plantation", min(50, population//3))
        if "sawmill" in built:
            if stock.get("Planks", 0) >= 3000:
                replace("sawmill", "stonemason")
            else:
                workers("sawmill", min(20, max(0, stock.get("Wood", 0)-town["needs_per_turn"].get("Wood", 0))//300))
        if "stonemason" in built:
            if stock.get("StoneBricks", 0) >= 1000:
                replace("stonemason", "bakery")
            else:
                workers("stonemason", min(20, stock.get("Stone", 0)//100))
        if "bakery" in built:
            workers("bakery", min(50, population//3, stock.get("Grain", 0)//100))
    return tuple(packet.choice().get("actions", ()))


def run(binary, map_seed, mode, trace, *, policy_seed=99, world_seed=2026):
    _train_only(map_seed)
    if mode == "witness" and (map_seed, world_seed) != (2114, 2026):
        raise ValueError("site-specific witness only valid on its development opening")
    if mode not in ("pass", "random", "economy", "guarded", "witness"):
        raise ValueError("unknown economic diagnosis mode")
    with bridge(binary, map_seed) as engine:
        state = engine.reset(world_seed)
        initial = {i: sum(t["population"] for t in n["settlements"]) for i, n in state.nation_observations.items()}
        rng = {i: RandomAgent(seed_for(policy_seed, "random", i)) for i in initial}
        reward = RewardCalculator()
        rows = defaultdict(list)
        totals = Counter()
        town18 = []
        while not state.episode_ended:
            selected = {}
            for i in state.nation_observations:
                view = faction(state, i, initial[i])
                options = plans(view)
                if mode == "random":
                    plan = rng[i].choose(options)
                elif mode == "guarded":
                    plan = rng[i].choose(guarded(view))
                elif mode == "economy":
                    plan = economy(view)
                elif mode == "witness" and 18 in view.settlements:
                    context = next(c for c in view.contexts[1:] if c.entity_id == 18)
                    plan = Plan(options[0].nation, tuple(SettlementDecision(j, witness(t, context) if j == 18 else ())
                                                         for j, t in view.settlements.items()))
                else:
                    plan = options[0]
                selected[i] = plan
                totals["faction_plans"] += 1
                covered = plan.key in {p.key for p in options}
                totals["faction_v2_covered"] += int(covered)
                print(json.dumps(dict(event="faction_opening", turn=state.turn, nation=i,
                                      faction_v2_covered=covered)), file=trace)
                # Record per-actor availability and selected commands, including pass.
                for context in view.contexts[1:]:
                    actions = next(d.actions for d in plan.settlements if d.settlement_id == context.entity_id)
                    totals["settlement_packets"] += 1
                    covered = any(actions == d.actions for p in options for d in p.settlements
                                  if d.settlement_id == context.entity_id)
                    totals["settlement_packets_covered"] += int(covered)
                    availability = {g["building_type"]: len(g["sites"]) for g in context.candidates["construct"]}
                    print(json.dumps(dict(event="opening", turn=state.turn, nation=i, settlement=context.entity_id,
                                          available_construction=availability, available_actions=sorted(context.candidates["actions"]),
                                          selected=actions, faction_v2_covered=covered,
                                          stock=view.settlements[context.entity_id]["inventory"]["stored"])), file=trace)
            batch = tuple(selected.values())
            response = engine.step(TurnRequest(state.turn, tuple(p.nation for p in batch if p.nation.actions),
                                                tuple(d for p in batch for d in p.settlements if d.actions)))
            actor_outcomes = {i: [] for i in selected}
            for p in batch:
                out = next((d.results for d in response.nation_decisions if d.nation_id == p.nation.nation_id), ())
                for k, (cmd, res) in enumerate(zip(p.nation.actions, out, strict=True)):
                    actor_outcomes[p.nation.nation_id].append(res["outcome"])
                    totals["nation_commands"] += 1
                    totals["nation_rejected"] += int(res["outcome"]["status"] == "rejected")
                    print(json.dumps(dict(event="command", turn=response.state.turn, nation=p.nation.nation_id,
                                          index=k, command=cmd, outcome=res["outcome"])), file=trace)
            for p in batch:
                for d in p.settlements:
                    queued = {}
                    out = next((x.results for x in response.settlement_decisions if x.settlement_id == d.settlement_id), ())
                    for k, (cmd, res) in enumerate(zip(d.actions, out, strict=True)):
                        outcome = res["outcome"]
                        actor_outcomes[p.nation.nation_id].append(outcome)
                        totals["settlement_commands"] += 1
                        totals["settlement_rejected"] += int(outcome["status"] == "rejected")
                        totals["construct"] += int(cmd["type"] == "construct")
                        effect = outcome.get("effect", {})
                        if effect.get("effect") == "project_queued":
                            queued[effect["project_id"]] = cmd["type"]
                            totals["queued"] += 1
                        if effect.get("effect") == "project_canceled":
                            totals["canceled"] += 1
                            totals["new_canceled"] += int(effect["project_id"] in queued)
                            totals["new_construct_canceled"] += int(queued.get(effect["project_id"]) == "construct")
                        print(json.dumps(dict(event="command", turn=response.state.turn, settlement=d.settlement_id,
                                              index=k, command=cmd, outcome=outcome)), file=trace)
            for i, town in response.state.settlement_observations.items():
                report = town["last_turn"]
                totals["completed"] += len(report["completed_projects"])
                totals["failed"] += len(report["failed_projects"])
                totals["employed"] += town["workforce"]["employed"]
                entry = dict(event="closing", turn=response.state.turn, settlement=i, population=town["population"],
                             stock=town["inventory"]["stored"], workforce=town["workforce"],
                             buildings=town["buildings"], projects=town["projects"], report=report)
                print(json.dumps(entry), file=trace)
                if i == 18:
                    town18.append(dict(turn=response.state.turn, population=town["population"],
                                       produced=report["produced"], consumed=report["population_consumed"], stock=entry["stock"],
                                       required=report["population_required"]))
                for field in ("produced", "population_consumed", "population_required", "production_consumed", "project_consumed"):
                    for good, count in report[field].items():
                        totals[f"{field}:{good}"] += count
            for i in selected:
                info = dict(reward(state, response, i, initial[i]), outcomes=actor_outcomes[i])
                reason = "eliminated" if i in response.lifecycle["extinct_nation_ids"] else "horizon" if response.state.episode_ended else None
                rows[i].append(dict(info, reason=reason))
                print(json.dumps(dict(event="reward", turn=response.state.turn, nation=i, **info)), file=trace)
            state = response.state
        summary = [summarize(rs, state.turn_limit, .95) for rs in rows.values()]
        metrics = {k: fmean(s[k] or 0 for s in summary) for k in ("mean_n", "final_population", "population_ratio", "critical_deficit_rate", "mean_reward", "survived", "success")}
        totals["last_positive_reward"] = max((i+1 for rs in rows.values() for i, r in enumerate(rs) if r["reward"]>0), default=0)
        totals["zero_rewards_turn21_plus"] = sum(r["reward"] == 0 for rs in rows.values() for r in rs[20:])
        # All actor commands; keep the two scopes explicit for diagnosis.
        totals["commands"] = totals["nation_commands"] + totals["settlement_commands"]
        totals["rejected"] = totals["nation_rejected"] + totals["settlement_rejected"]
        return dict(mode=mode, seed=map_seed, world_seed=world_seed, policy_seed=policy_seed, totals=totals, metrics=metrics,
                    faction_metrics=summary, town18=town18)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--map-seed", type=int, default=2114, choices=TRAIN_MAPS)
    parser.add_argument("--mode", nargs="+",
                        choices=("pass", "random", "economy", "guarded", "witness"))
    parser.add_argument("--probe-sites", action="store_true")
    args = parser.parse_args()
    modes = args.mode or ["pass", "random", "economy", "guarded"] + (["witness"] if args.map_seed == 2114 else [])
    if "witness" in modes and args.map_seed != 2114:
        parser.error("witness requires --map-seed 2114")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.probe_sites:
        result = probe(args.bridge, args.map_seed)
        (args.output/"sites.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("productive_sites", {i: sum(b["productivity"]>0 for b in sites) for i, sites in result.items()})
    for mode in modes:
        with (args.output/f"{mode}.jsonl").open("x", encoding="utf-8") as trace:
            result = run(args.bridge, args.map_seed, mode, trace)
        (args.output/f"{mode}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(mode, result["metrics"], result["totals"], flush=True)


if __name__ == "__main__":
    main()
