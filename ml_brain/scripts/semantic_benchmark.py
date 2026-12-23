"""Run python -m ml_brain.scripts.semantic_benchmark --bridge target/debug/simulation_bridge.exe"""
import argparse
import json
from math import ceil
import platform
from random import Random
from statistics import median
import sys
from time import perf_counter_ns
import tracemalloc

from .benchmark_encoder import SCENARIO, category_bytes
from ..algorithms.td_falcon import Config, Mode, TDFalcon
from ..algorithms.td_falcon.art import Category, complement
from ..contracts import DecisionContext
from ..environment import DualRoleEnvironment
from ..policies.candidates import CandidatePacket
from ..policies.encoder import Encoder as Baseline
from ..policies.encoding import Encoder, Profile, observation
from ..policies.sequential import DomainConfig, build_packet

SEED = 7


def measure(fn, repeats):
    fn()
    samples = []
    for _ in range(repeats):
        start = perf_counter_ns()
        fn()
        samples.append((perf_counter_ns() - start) / 1000)
    return [round(median(samples), 3), round(sorted(samples)[ceil(.95 * repeats) - 1], 3)]


def select(enc, model, s):
    if isinstance(enc, Baseline):
        return enc.resolve(s, model.select_action(enc.state(s), enc.legal(s)))
    return enc.select_index(model, s)


def scale(enc, state, time):
    # Independent synthetic committed points avoid quadratic training costs.
    rng = Random(SEED)
    model = TDFalcon(Config(enc.state_dim, enc.action_dim), Mode.EVAL)
    s, a = enc.state(state), enc.legal(state)[0]
    for count in (1, 10, 100, 500):
        while len(model._nodes) < count:
            model._nodes.append(Category(complement(tuple(rng.random() for _ in s)),
                                         complement(tuple(rng.random() for _ in a)), (.5, .5)))
        yield dict(categories=len(model._nodes), bytes=category_bytes(model._nodes),
                   predict=time(lambda: model.predict_q(s, a)),
                   select=time(lambda: select(enc, model, state)))


def run(turn, role, kind, bins, time):
    actor, obs = next(iter(getattr(turn, role + "_observations").items()))
    contract = turn.decision_contract
    ctx = DecisionContext(turn.turn, actor, role, getattr(turn, role + "_action_types"),
                          0, float("inf"), contract.command_limit,
                          getattr(contract, role + "s")[actor], contract.version)
    domains = DomainConfig(bins)

    def choose(s):
        stage = s.head.stage
        if stage.parameter == "type":
            return s.head.valid_indices[stage.options.index("stop" if s.commands else kind)]
        if stage.parameter == "more":
            return stage.options.index("add" if len(s.history) == 1 else "done")
        return s.head.valid_indices[0]

    def packet(fn):
        return build_packet(obs, ctx, turn.turn_limit - turn.turn, fn, domains=domains)

    choice, trace = packet(choose)
    opening = trace[0].state
    cursor = CandidatePacket(obs, ctx)
    stages = {}
    for step in trace:
        name = step.state.head.stage.parameter
        if name not in stages:
            stage = cursor.stage
            stages[name] = dict(raw=step.state.raw_count, offered=len(step.state.head.valid_indices),
                                discretize=time(lambda: domains.project_stage(stage, cursor, obs)),
                                domain=time(lambda: cursor.stage),
                                project_including_domain=time(lambda: domains.project(cursor, obs)))
        cursor.choose(step.raw_value)
    result = dict(role=role, command=kind, bins=bins, stages=stages,
                  parse=time(lambda: json.loads(opening.observation)),
                  history_bytes=category_bytes(tuple(step.action for step in trace)), profiles={})
    for name in ("v1", "compact", "detailed"):
        enc = Baseline() if name == "v1" else Encoder(opening, Profile(name))
        model = TDFalcon(Config(enc.state_dim, enc.action_dim, state_vigilance=1., seed=SEED))
        for step in trace:
            if not step.forced:
                model.learn(enc.state(step.state), enc.action(step.state, step.action.index), 1.)
        model.mode = Mode.EVAL

        def build():
            return packet(lambda s: select(enc, model, s))

        assert build()[0] == choice
        metrics = dict(dims=[enc.state_dim, enc.action_dim], categories=len(model._nodes),
                       packet=time(build), steps={})
        tracemalloc.start()
        build()
        metrics["packet_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        if name != "v1":
            metrics["base"] = time(lambda: observation.features(role, obs, enc.detailed))
            metrics["cache_bytes"] = category_bytes((enc._key, enc._cached))
        if bins == 16 and kind in ("subsidize", "publish_market_offers"):
            metrics["scale"] = list(scale(enc, opening, time))
            metrics["estimated_10000_bytes"] = metrics["scale"][-1]["bytes"] * 20
        for step in trace:
            s = step.state
            parameter = s.head.stage.parameter
            if parameter in metrics["steps"]:
                continue
            x, actions = enc.state(s), enc.legal(s)
            position = model.select_index(x, actions)
            if name == "v1":
                recover = lambda: enc.resolve(s, actions[position])
            else:
                recover = lambda: s.head.valid_indices[position]
            row = dict(state=time(lambda: enc.state(s)), candidates=time(lambda: enc.legal(s)),
                       predict=time(lambda: model.predict_q(x, actions[0])),
                       select=time(lambda: select(enc, model, s)), recover=time(recover),
                       bytes=category_bytes((x, actions)))
            if name != "v1":
                row["dynamic"] = time(lambda: enc._dynamic(s))
            metrics["steps"][parameter] = row
        result["profiles"][name] = metrics
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    with DualRoleEnvironment(args.bridge, SCENARIO, command_limit=3) as env:
        turn = env.reset(SEED)
    rows = []
    for role, kind in (("settlement", "construct"), ("nation", "subsidize"),
                       ("settlement", "publish_market_offers"), ("nation", "set_tax_rate")):
        for bins in ((16,) if kind == "construct" else (8, 16, 32, 64)):
            rows.append(run(turn, role, kind, bins, lambda fn: measure(fn, args.repeats)))
    print(json.dumps(dict(seed=SEED, scenario=SCENARIO, python=sys.version, os=platform.platform(),
                          cpu=platform.processor(), repeats=args.repeats, strategy="context",
                          timings="microseconds [median,p95]", rows=rows), indent=1))


if __name__ == "__main__":
    main()
