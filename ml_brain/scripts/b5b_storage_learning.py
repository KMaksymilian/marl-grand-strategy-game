"""Replay a two-turn Rust storage decision and test CUDA TD credit."""

import argparse
from dataclasses import dataclass, field, replace
from itertools import combinations
import json
from math import isclose
import os
from pathlib import Path
import subprocess

from ml_brain import DecisionContext
from ml_brain.episodes.rewards import Reward, RewardContext, SettlementReward
from ml_brain.episodes.transitions import CreditAssignment, Discount
from ml_brain.policies.candidates import CandidateStage
from ml_brain.policies.context import provide
from ml_brain.policies.encoding import Encoder
from ml_brain.policies.encoding.contextual import ContextEncoder
from ml_brain.policies.sequential import Decision, DecisionState, DomainConfig, build_packet
from ml_brain.policies.space import PolicySpace

from .b5b_storage_td import CREDIT, run


ROOT = Path(__file__).resolve().parents[2]
COMMAND = "set_storage_order"
OPTIONS = ("Bread", "Stone")
DISCOUNT = Discount()


class StorageDomain(DomainConfig):
    """Mask experiment-controlled choices while keeping the full Rust order."""

    def project(self, packet, observation):
        stage = super().project(packet, observation)
        if stage.parameter == "type" and COMMAND in stage.options:
            return CandidateStage("type", (COMMAND,))
        if stage.parameter == "resource":
            values = (stage.options[0],) if packet.items else OPTIONS
            if not all(value in stage.options for value in values):
                raise ValueError(f"storage mask introduces an illegal option: {stage}")
            return CandidateStage("resource", values)
        return stage


@dataclass
class Variant:
    opening: DecisionState
    trace: tuple[Decision, ...]
    following: DecisionState
    feedback: tuple[Reward, Reward]
    returns: float
    details: dict

    @property
    def choice(self):
        return next(decision.state for decision in self.trace if not decision.forced)


@dataclass
class Case:
    name: str
    split: str
    variants: dict[str, Variant] = field(default_factory=dict)


def context(obs, commands):
    return DecisionContext(
        obs["turn"], obs["settlement_id"], "settlement", commands, 0, float("inf"),
        command_limit=1, decision_contract_version=3,
        candidates={"construct": [], "construction_limits": {}, "actions": {
            command: [[{"name": "resource", "values": obs["inventory"]["storage_order"]}]]
            for command in commands
        }},
    )


def turn_details(obs, reward):
    last = obs["last_turn"]

    def pair(values):
        return {key: values.get(key, 0) for key in OPTIONS}

    produced = pair(last.get("produced", {}))
    tax = pair(last.get("production_tax", {}))
    lost = pair(last.get("lost", {}))
    return dict(
        turn=obs["turn"], accepted={key: produced[key] - tax[key] - lost[key] for key in OPTIONS},
        rejected=lost, stock=pair(obs["inventory"]["stored"]),
        consumed=pair(last.get("population_consumed", {})),
        needs=pair(obs["needs_per_turn"]), satisfaction=last["satisfaction_percent"],
        happiness=obs["happiness"], population=obs["population"], gold=obs["gold"],
        reward=reward.value, reward_components=dict(reward.components),
    )


def make_variant(row):
    obs = row["opening"]
    after, final = row["turns"]
    first = row["first"]
    domains = StorageDomain()
    packet, trace = build_packet(
        obs, context(obs, (COMMAND,)), 2,
        lambda state: state.head.valid_indices[state.head.stage.options.index(first)],
        domains=domains,
    )
    if "fixed_plan" in row:
        projection = json.dumps(row["fixed_plan"], sort_keys=True)
        trace = tuple(replace(d, state=replace(d.state, projection=projection)) for d in trace)
    voluntary = [d for d in trace if not d.forced]
    if len(voluntary) != 1 or voluntary[0].state.head.stage.options != OPTIONS:
        raise ValueError(f"{row['case']}: expected exactly one two-way choice")
    if packet["actions"] != [{"type": COMMAND, "order": after["inventory"]["storage_order"]}]:
        raise ValueError(f"{row['case']}: CandidatePacket and applied Rust order differ")
    stop, stop_trace = build_packet(after, context(after, ()), 1, None, domains=domains)
    if stop.get("actions") or len(stop_trace) != 1 or not stop_trace[0].forced:
        raise ValueError(f"{row['case']}: second turn must be a forced STOP")
    reward = SettlementReward()
    feedback = tuple(
        reward(RewardContext("settlement", obs["settlement_id"], obs, before, end, (), False, False))
        for before, end in ((obs, after), (after, final))
    )
    details = dict(order=after["inventory"]["storage_order"],
                   turns=[turn_details(snapshot, value) for snapshot, value in zip(row["turns"], feedback)])
    return Variant(trace[0].state, trace, stop_trace[0].state, feedback,
                   feedback[0].value + DISCOUNT.environment * feedback[1].value, details)


def load_cases(*, mixed=False):
    rust = subprocess.run(
        ["cargo", "test", "--offline", "-p", "simulation_core", "--test",
         "b5b_storage_tests", "storage_learning_cases", "--", "--nocapture"],
        cwd=ROOT, env=dict(os.environ, B5B_STORAGE_LEARNING_SNAPSHOTS="1"),
        stdout=subprocess.PIPE, text=True, encoding="utf-8", check=True,
    )
    cases = {}
    for line in rust.stdout.splitlines():
        if line.startswith("B5B_LEARNING "):
            row = json.loads(line.removeprefix("B5B_LEARNING "))
            if not mixed and row["split"].startswith("mix_"):
                continue
            case = cases.setdefault(row["case"], Case(row["case"], row["split"]))
            if case.split != row["split"] or row["first"] in case.variants:
                raise ValueError(f"inconsistent fixture {case.name}")
            case.variants[row["first"]] = make_variant(row)
    expected = {"train", "validation", "control", "diagnostic"}
    if mixed:
        expected.update(("mix_train", "mix_validation"))
    if {case.split for case in cases.values()} != expected:
        raise ValueError("missing Rust learning fixtures")
    for case in cases.values():
        if set(case.variants) != set(OPTIONS) or len({v.choice for v in case.variants.values()}) != 1:
            raise ValueError(f"{case.name}: counterfactuals must start at the same decision")
    return tuple(cases.values())


def strategy_orders(obs):
    """Audit the opt-in strategy projection separately from the B.5B mask."""
    domains = DomainConfig(space=PolicySpace())

    def packet(strategy=None):
        def choose(state):
            head = state.head
            value = COMMAND if head.stage.parameter == "type" else strategy or head.stage.options[0]
            return head.valid_indices[head.stage.options.index(value)]

        return build_packet(obs, context(obs, (COMMAND,)), None, choose, domains=domains)

    _, trace = packet()
    stage = next(d.state.head.stage for d in trace if d.state.head.stage.parameter == "storage_strategy")
    return {strategy: packet(strategy)[0]["actions"][0]["order"] for strategy in stage.options}


def best_actions(case):
    best = max(v.returns for v in case.variants.values())
    return [action for action in OPTIONS if isclose(case.variants[action].returns, best, abs_tol=1e-12)]


def audit(cases):
    sample = cases[0].variants["Bread"].choice
    encoders = dict(M0=Encoder(sample), M2=ContextEncoder(sample, "contextual"))
    states = {case.name: case.variants["Bread"].choice for case in cases}
    pairs = []
    for left, right in combinations(cases, 2):
        if not set(best_actions(left)).isdisjoint(best_actions(right)):
            continue
        a, b = states[left.name], states[right.name]
        pairs.append(dict(
            cases=[left.name, right.name], best=[best_actions(left), best_actions(right)],
            equal_opening_vectors={name: enc.state(a) == enc.state(b) for name, enc in encoders.items()},
            equal_action_vectors={name: enc.legal(a) == enc.legal(b) for name, enc in encoders.items()},
        ))
    out = {}
    for case in cases:
        state = states[case.name]
        obs = json.loads(state.observation)
        a, b = (case.variants[action] for action in OPTIONS)
        turns = list(zip(a.details["turns"], b.details["turns"]))
        strategy = strategy_orders(obs)
        features = provide(state)["features"]
        keys = ("capacity", "fullness", "needs_known", "pending_known", *(
            f"{feature}.{material}" for feature in ("stock", "need", "output", "pending", "loss", "priority")
            for material in OPTIONS
        ))
        out[case.name] = dict(
            split=case.split, best=best_actions(case),
            first_outcome_difference=next((x["turn"] for x, y in turns if x != y), None),
            first_reward_difference=next((x["turn"] for x, y in turns if x["reward"] != y["reward"]), None),
            legal=list(state.head.stage.options),
            distinct_action_vectors={name: len(set(enc.legal(state))) == 2 for name, enc in encoders.items()},
            m2_features={key: features[key] for key in keys},
            strategy_orders=strategy,
            strategy_has_same_pair_precedence={
                key: any(order.index(key) < order.index(other) for order in strategy.values())
                for key, other in (OPTIONS, OPTIONS[::-1])
            },
            opening=dict(inventory=obs["inventory"], needs=obs["needs_per_turn"],
                         production_recipes=[recipe for bp in obs.get("building_types", ())
                                             for recipe in bp.get("recipes", ())]),
            variants={key: dict(v.details, discounted_return=v.returns) for key, v in case.variants.items()},
        )
    return dict(cases=out, opposite_best_pairs=pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--seeds", type=int, nargs="+", default=(42, 43, 44))
    parser.add_argument("--repeats", type=int, default=24)
    parser.add_argument("--credit", choices=(CreditAssignment.SARSA_LAMBDA.value,
                                             CreditAssignment.TURN_RETURN.value), default=CREDIT.value)
    args = parser.parse_args()
    if args.out is None:
        args.out = Path("target/b5b-sarsa.json" if args.credit == CREDIT.value
                        else "target/b5b-storage-learning.json")
    if args.repeats < 2:
        parser.error("--repeats must be at least two")
    cases = load_cases()
    checks = audit(cases)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report = dict(sha=sha, reward=SettlementReward.version, gamma=DISCOUNT.environment,
                  preflight=checks, seeds=args.seeds, repeats=args.repeats,
                  trials={seed: run(cases, seed, args.repeats, args.credit) for seed in args.seeds})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
