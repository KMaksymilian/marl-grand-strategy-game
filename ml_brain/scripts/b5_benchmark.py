"""Run as a module. See docs/rl/b5-benchmark.md for the baseline checkout."""
import argparse
import json
from itertools import cycle, islice
from math import ceil
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from statistics import median, mean
from time import perf_counter_ns

import psutil

from .semantic_benchmark import (Category, Config, DecisionContext, DomainConfig,
                                 DualRoleEnvironment, Encoder, Mode, Profile,
                                 SEED, TDFalcon, build_packet, complement)
from ..policies.td_online import TDFalconLearner


def opening(bridge):
    with DualRoleEnvironment(bridge, "scenarios/reference-trade.toml", command_limit=3) as env:
        turn = env.reset(SEED)
    actor, obs = next(iter(turn.settlement_observations.items()))
    contract = turn.decision_contract
    ctx = DecisionContext(turn.turn, actor, "settlement", turn.settlement_action_types,
                          0, float("inf"), contract.command_limit,
                          contract.settlements[actor], contract.version)
    _, steps = build_packet(obs, ctx, turn.turn_limit - turn.turn,
                            lambda s: s.head.valid_indices[s.head.stage.options.index("stop")],
                            domains=DomainConfig(16))
    state = steps[0].state
    return state, Encoder(state, Profile("compact"))


def stats(values):
    result = dict(median=median(values), mean=mean(values), n=len(values))
    for p in (95, 99):
        if len(values) >= (20 if p == 95 else 100):
            result[f"p{p}"] = sorted(values)[ceil(len(values)*p/100)-1]
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", default="target/debug/simulation_bridge.exe")
    parser.add_argument("--checkpoint")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 500, 1000, 5000, 10000, 25000, 50000])
    parser.add_argument("--device", default="python")
    args = parser.parse_args()
    cuda = args.device.startswith("cuda")
    if cuda:
        import torch
        torch.cuda.init()

    def measure(fn, repeats=args.repeats):
        fn()
        durations = []
        for _ in range(repeats):
            if cuda:
                torch.cuda.synchronize()
            start = perf_counter_ns()
            fn()
            if cuda:
                torch.cuda.synchronize()
            durations.append((perf_counter_ns() - start)/1e6)
        result = stats(durations)
        result["per_second"] = 1000/result["mean"]
        return result

    state, enc = opening(args.bridge)
    x, legal = enc.state(state), enc.legal(state)
    config = Config(len(x), len(legal[0]), state_vigilance=.999, action_vigilance=.999)
    for size in ([None] if args.checkpoint else args.sizes):
        if size is None:
            start = perf_counter_ns()
            original = TDFalcon.load(args.checkpoint)
            load_ms = (perf_counter_ns()-start)/1e6
            model = TDFalcon(replace(original.config, backend=args.device)) if args.device != "python" else original
            model._nodes = original._nodes
            model._updates = original._updates
        else:
            model = TDFalcon(replace(config, backend=args.device) if args.device != "python" else config)
            # One exact hit, remaining states fail vigilance.
            other = tuple(1-v for v in x)
            model._nodes = [Category(complement(other if i else x),
                                     complement(legal[i % len(legal)]), (.75, .25))
                            for i in range(size)]
            model._updates = size
        model.mode = Mode.EVAL
        row = dict(device=args.device, categories=model.get_metrics()["categories"],
                   legal=len(legal), checkpoint=args.checkpoint,
                   encode=measure(lambda: (enc.state(state), enc.legal(state))))
        for label, kwargs in (("trace", dict(emit=lambda _: None, trace=True)), ("minimal", {})):
            learner = TDFalconLearner(model, enc, **kwargs)
            row[label] = measure(lambda: learner.select_action(state))
        row["bootstrap"] = measure(lambda: learner.max_q(state))
        row["grid"] = {}
        for width in (1, 5, 16, 50, 100):
            actions = tuple(islice(cycle(legal), width))
            row["grid"][width] = dict(search=measure(lambda: model.score_actions(x, actions)),
                                      select=measure(lambda: model.select_index(x, actions)))
        if size:
            model.mode = Mode.TRAIN
            row["learn"] = measure(lambda: model.learn(x, legal[0], .6))
        else:
            row["load_ms"] = load_ms
            with TemporaryDirectory() as folder:
                start = perf_counter_ns()
                model.save(Path(folder)/"snapshot.json")
                row["save_ms"] = (perf_counter_ns()-start)/1e6
        if cuda:
            m = model._memory
            row.update(weights=str(m.rows.device), dtype=str(m.rows.dtype),
                       allocated=torch.cuda.memory_allocated(), peak=torch.cuda.max_memory_allocated())
            # Isolate the actual state channel reduction with resident operands.
            resident = m.rows.new_tensor(complement(x))
            events = []
            for _ in range(args.repeats + 1):
                begin, end = torch.cuda.Event(True), torch.cuda.Event(True)
                begin.record()
                overlap = torch.minimum(resident, m.state[:m.size]).sum(-1)
                end.record()
                end.synchronize()
                events.append(begin.elapsed_time(end))
            row.update(result=str(overlap.device), channel=stats(events[1:]))
            torch.cuda.reset_peak_memory_stats()
        row["rss"] = psutil.Process().memory_info().rss
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
