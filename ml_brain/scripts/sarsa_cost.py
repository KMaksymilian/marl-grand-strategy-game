"""Microbenchmark confirmed updates only, on identical deterministic test packets."""
import json
from statistics import median
from time import perf_counter

import psutil
import torch

from ..algorithms.td_falcon import Config, TDFalcon
from ..episodes.transitions import training_batch
from ..policies.td_online import TDFalconLearner
from ..tests.test_sarsa import ExactEncoder, packet


def measure(backend, actors, horizon, turns):
    gpu = backend == "cuda"
    model = TDFalcon(Config(1, 1, backend=backend, state_vigilance=1.))
    learners = [TDFalconLearner(model, ExactEncoder(), trace_horizon_turns=horizon or 1)
                for _ in range(actors)]
    stream = [(learners[i], packet(t, (t % 5 - 2)/4, keys=[t % 13], actor=i,
                                   terminal=t == turns-1))
              for t in range(turns) for i in range(actors)]
    if gpu:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    start = perf_counter()
    for learner, steps in stream:
        if not horizon:
            steps = training_batch(steps, lambda state: learner.scale.decode(
                max(model.score_actions(learner.encoder.state(state), learner.encoder.legal(state)))))
        learner.learn_trajectory(steps)
    if gpu:
        torch.cuda.synchronize()
    elapsed = perf_counter()-start
    return dict(seconds=elapsed, ms=1000*elapsed/len(stream), categories=len(model._nodes),
                rss_mib=psutil.Process().memory_info().rss/2**20,
                gpu_mib=torch.cuda.max_memory_allocated()/2**20 if gpu else 0,
                values=[node.value[0] for node in model._nodes])


def main():
    torch.set_num_threads(1)
    reference = {}
    for backend in ("python", "cpu", "cuda"):
        if backend == "cuda" and not torch.cuda.is_available():
            continue
        measure(backend, 1, 10, 15)
        for actors in (1, 4):
            for horizon in (0, 1, 10):
                rows = [measure(backend, actors, horizon, 80) for _ in range(3)]
                for row in rows:
                    values = row.pop("values")
                    assert values == reference.setdefault((actors, horizon), values)
                print(json.dumps(dict(backend=backend, actors=actors, horizon=horizon,
                                      **{k: median(r[k] for r in rows) for k in rows[0]})), flush=True)


if __name__ == "__main__":
    main()
