"""Stage 3 diagnostic. Run as python -m ml_brain.scripts.benchmark_encoder --bridge PATH."""

import argparse
from dataclasses import replace
import json
from math import ceil
import platform
from statistics import median
import sys
from time import perf_counter_ns

from ..algorithms.td_falcon import Config, Mode, TDFalcon
from ..contracts import DecisionContext
from ..environment import DualRoleEnvironment
from ..episodes.sequential import _start
from ..policies.encoder import Encoder
from ..policies.numeric import ACTION_TYPES, Head, discretize
from ..policies.sequential import build_packet

SEEDS = (7, 42)
SCENARIO = "scenarios/ml-brains-evaluation.toml"


def collect(bridge):
    pairs, sizes = [], []
    for seed in SEEDS:
        with DualRoleEnvironment(bridge, SCENARIO, command_limit=10) as env:
            turn = env.reset(seed)
        contract = turn.decision_contract
        for role, actors in (("nation", contract.nations), ("settlement", contract.settlements)):
            counts = [len(_start(turn, (role, key)).head.valid_indices) for key in actors]
            sizes.append(dict(seed=seed, role=role, opening_counts=counts))
        key = sorted(contract.settlements)[SEEDS.index(seed)]
        context = DecisionContext(turn.turn, key, "settlement", turn.settlement_action_types,
                                  0, float("inf"), contract.command_limit,
                                  contract.settlements[key], contract.version)
        for resource in range(26):
            def choose(state):
                return {"type": ACTION_TYPES.index("publish_market_offers") if not state.commands else 0,
                        "more": int(len(state.history) == 1), "resource": resource}.get(state.head.stage.parameter, state.head.valid_indices[0])

            _, trace = build_packet(turn.settlement_observations[key], context,
                                    turn.turn_limit - turn.turn, choose)
            stages = {}
            for step in trace:
                stages.setdefault(step.state.head.stage.parameter, step.state)
            widths = {k: len(v.head.valid_indices) for k, v in stages.items()}
            if not resource:
                sizes.append(dict(seed=seed, settlement=key, widths=widths))
            assert widths == sizes[-1]["widths"] and widths["resource"] == 26
            side = stages["side"]
            assert tuple(side.head.stage.options) == ("buy", "sell")
            pairs.append((side, resource % 2))
    return pairs, sizes, stages


def category_bytes(nodes):
    # Reachable CPython objects, counting shared references only once.
    seen = set()

    def size(obj):
        if id(obj) in seen:
            return 0
        seen.add(id(obj))
        children = obj if isinstance(obj, (tuple, list)) else ()
        if isinstance(obj, dict):
            children = obj.values()
        elif hasattr(obj, "__dict__"):
            children = (vars(obj),)
        return sys.getsizeof(obj) + sum(map(size, children))

    return size(nodes)


def probe(enc, pairs, rho, ablate):
    model = TDFalcon(Config(enc.state_dim, enc.action_dim, state_vigilance=rho, seed=7))
    rows = []
    for s, label in pairs:
        bare = replace(s, history=())
        rows.append((enc.state(bare if ablate == "both" else s),
                     enc.legal(bare if ablate != "none" else s), label))
    # Synthetic rule: even resource slot -> buy, odd -> sell. Same legal head.
    for state, actions, label in rows:
        for i, action in enumerate(actions):
            model.learn(state, action, float(i == label))
    model.mode = Mode.EVAL
    chosen = [actions.index(model.select_action(s, actions)) for s, actions, _ in rows]
    winners = [tuple(model._lookup(s, a)[2] for a in actions) for s, actions, _ in rows]
    exact = merged = conflicts = 0
    for i, (s, actions, label) in enumerate(rows):
        for j, (other, _, target) in enumerate(rows[:i]):
            if s == other:
                exact += 1
                continue
            # Final committed winners for corresponding actual options, excluding misses.
            shared = any(a is not None and a == b
                         for a, b in zip(winners[i], winners[j], strict=True))
            merged += shared
            conflicts += shared and label != target
    return dict(ablate_history=ablate, rho=rho, state_equal_pairs=exact,
                art_pairs_distinct_states=merged, art_pairs_opposite_labels=conflicts,
                correct=sum(i == row[2] for i, row in zip(chosen, rows, strict=True)),
                n=len(rows), categories=len(model._nodes), category_bytes=category_bytes(model._nodes))


def measure(fn, repeats):
    fn()
    samples = []
    for _ in range(repeats):
        start = perf_counter_ns()
        fn()
        samples.append((perf_counter_ns() - start) / 1e6)
    return dict(median_ms=median(samples), p95_ms=sorted(samples)[ceil(.95 * repeats) - 1])


def latency(enc, s, repeats, grid=None, categories=1):
    if grid:
        original = s
        s = replace(s, head=Head(discretize(s.head.stage, grid)))
    model = TDFalcon(Config(enc.state_dim, enc.action_dim, seed=7))
    for index in s.head.valid_indices[:categories]:
        model.learn(enc.state(s), enc.action(s, index), 1.)
    model.mode = Mode.EVAL

    def choose():
        state, actions = enc.state(s), enc.legal(s)
        index = enc.resolve(s, model.select_action(state, actions))
        if grid:
            return original.head.stage.options.index(s.head.stage.options[index])
        return index

    count = len(s.head.valid_indices)
    result = dict(parameter=s.head.stage.parameter, grid=grid, count=count, categories=len(model._nodes),
                  state=measure(lambda: enc.state(s), repeats),
                  one_action=measure(lambda: enc.action(s, s.head.valid_indices[-1]), repeats))
    if count <= 4096:
        actions = enc.legal(s)
        result.update(action_collisions=count - len(set(actions)),
                      encode_all=measure(lambda: (enc.state(s), enc.legal(s)), repeats),
                      full_choice=measure(choose, repeats))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--repeats", type=int, default=20)
    args = parser.parse_args()
    pairs, sizes, stages = collect(args.bridge)
    enc = Encoder()
    print(json.dumps(dict(
        schema=enc.version, python=platform.python_version(), platform=platform.platform(), seeds=SEEDS, scenario=SCENARIO,
        dimensions=[enc.state_dim, enc.action_dim], repeats=args.repeats, domains=sizes,
        probes=[probe(enc, pairs, rho, ablate) for ablate in ("none", "action", "both") for rho in (.75, .90, .95, 1.)],
        timings=[latency(enc, stages[key], args.repeats, grid) for key, grid in
                 (("side", None), ("units", None), ("price_per_unit", None),
                  ("price_per_unit", 256), ("price_per_unit", 1024))] + [
                     latency(enc, stages[key], args.repeats, grid, 8)
                     for key, grid in (("units", None), ("price_per_unit", 1024))],
    ), indent=2))


if __name__ == "__main__":
    main()
