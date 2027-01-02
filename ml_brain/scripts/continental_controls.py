"""Run scripted continental controls on the batch validation seeds."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.training import batch
from ml_brain.training.batch_metrics import welfare
from ml_brain.training.episode import Controller, run_episode
from ml_brain.training.rewards import SettlementReward


class Idle:
    def decide(self, observation, context):
        return {"kind": "abstain"}


class SurplusGrain:
    """Sell grain above two turns of direct need at three gold per unit."""

    def decide(self, observation, context):
        trade = observation["trade"]
        limits = trade["limits"]
        grain = observation["inventory"]["stored"].get("Grain", 0)
        reserve = 2 * observation["needs_per_turn"].get("Grain", 0)
        units = min(max(0, grain - reserve), limits["open_offer_units"])
        offers = []
        if units and limits["offer_slots"]:
            offers.append(dict(resource="Grain", side="sell", units=units, price_per_unit=3))
        if trade["market_offers"] == offers:
            return {"kind": "abstain"}
        action = dict(type="publish_market_offers", offers=offers) if offers else dict(type="clear_market_offers")
        if action["type"] not in context.allowed_action_types:
            return {"kind": "abstain"}
        return {"kind": "actions", "actions": [action]}


class LoggingCamp:
    """Build on the most accessible legal site and staff the completed camp."""

    def decide(self, observation, context):
        if observation["turn"] == 0 and "construct" in context.allowed_action_types:
            sites = (observation["territory"][i] for group in context.candidates["construct"]
                     if group["building_type"] == "logging_camp" for i in group["sites"])
            tile = max(sites, key=lambda tile: tile["access_efficiency"], default=None)
            if tile is not None:
                action = dict(type="construct", building_type="logging_camp", position=tile["position"])
                return {"kind": "actions", "actions": [action]}
        if "set_building_workers" in context.allowed_action_types:
            for camp in observation["buildings"]:
                if (camp["building_type"] == "logging_camp" and camp["active"]
                        and camp["requested_workers"] != camp["max_workers"]):
                    action = dict(type="set_building_workers", building_id=camp["building_id"],
                                  workers=camp["max_workers"])
                    return {"kind": "actions", "actions": [action]}
        return {"kind": "abstain"}


POLICIES = {"idle": Idle, "reference": ReferenceSettlementAgent, "surplus_grain": SurplusGrain,
            "logging_camp": LoggingCamp}


def control(policy, index, base_seed, *, scenario="scenarios/continental-training.toml",
            world=None, bots=None, agent_factory=None, capture_camps=False):
    plan = batch.Plan(scenario=str(scenario))
    world = batch.derive(base_seed, "validation", index) if world is None else world
    bots = batch.derive(base_seed, "eval-bots", index) if bots is None else bots
    actor = ("settlement", 0)
    rows = []
    opening = {}
    joint_actions = []
    outcomes = Counter()

    def resolve(key, period):
        if key == actor:
            if period:
                raise RuntimeError("controlled settlement changed owner")
            return Controller(agent=(agent_factory or POLICIES[policy])())
        bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
        return Controller(agent=bot())

    def observe(ctx):
        if (ctx.role, ctx.actor_id) == actor:
            if not rows:
                opening.update(sha256=batch.digest(ctx.before), welfare=welfare(ctx.before))
            if ctx.after is None or ctx.owner_changed:
                raise RuntimeError("controlled settlement lost")
            after = ctx.after
            last = after["last_turn"]
            rows.append(dict(turn=after["turn"], observation_sha256=batch.digest(after),
                             welfare=welfare(after), gold=after["gold"], population=after["population"],
                             happiness=after["happiness"], satisfaction=last["satisfaction_percent"],
                             produced=last["produced"], missing=last["missing_needs"], trades=last["market_trades"],
                             trade_units=last["market_trade_units"], trade_gold=last["gold_received"]))
            if capture_camps:
                camps = [b for b in after["buildings"] if b["building_type"] == "logging_camp" and b["active"]]
                rows[-1].update(active_camps=len(camps), camp_workers=sum(b["current_workers"] for b in camps))
        return SettlementReward()(ctx)

    def emit(event):
        if event["event"] == "actor_turn":
            joint_actions.append((event["role"], event["actor_id"], event["status"],
                                  event["actions"], event["results"]))
            if (event["role"], event["actor_id"]) == actor:
                outcomes.update(row["outcome"]["status"] for row in event["results"])
        if event["event"] == "turn":
            rows[-1]["joint_action_result_sha256"] = batch.digest(joint_actions)
            joint_actions.clear()

    with batch.environment(plan) as env:
        report = run_episode(env, seed=world, policy_seed=bots, resolve=resolve, reward=observe,
                             emit=emit, retain_trajectories=False)
    if report.failure or report.reason != "terminated" or report.turns != 100 or len(rows) != 100:
        raise RuntimeError(report.failure or "expected 100 confirmed joint turns")
    fallbacks = sum(metric.fallbacks for metric in report.metrics)
    if fallbacks:
        raise RuntimeError(f"{fallbacks} unexpected actor fallbacks")
    last = rows[-1]
    return dict(policy=policy, world_seed=world, policy_seed=bots, opening=opening,
                welfare=last["welfare"], gold=last["gold"], population=last["population"],
                happiness=last["happiness"], mean_satisfaction=mean(r["satisfaction"] for r in rows),
                shortage_turns=sum(bool(r["missing"]) for r in rows),
                missing_turns_by_resource=dict(Counter(k for r in rows for k in r["missing"])),
                wood_produced=sum(r["produced"].get("Wood", 0) for r in rows),
                trade_gold=sum(r["trade_gold"] for r in rows), trades=sum(r["trades"] for r in rows),
                applied=outcomes["applied"], rejected=outcomes["rejected"], fallbacks=fallbacks,
                trajectory_sha256=batch.digest(rows), turns=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--policy", choices=POLICIES, help="run only this settlement policy")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    summaries = []
    for index in range(3):
        for policy in ([args.policy] if args.policy else POLICIES):
            result = control(policy, index, args.seed)
            trace = args.output / f"{index}-{policy}.jsonl"
            rows = result.pop("turns")
            trace.write_text("".join(json.dumps(row, allow_nan=False) + "\n" for row in rows), encoding="utf8")
            summaries.append(result)
            print(index, policy, result["welfare"], flush=True)
    (args.output / "summary.json").write_text(json.dumps(summaries, indent=2, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    main()
