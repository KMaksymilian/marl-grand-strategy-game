"""Matched Rust counterfactuals. A keeps the original sample, B adds independent mixed demand."""
import json
from time import perf_counter
from statistics import mean

from .b5b_storage_learning import load_cases
from .b5b_storage_td import CREDIT, _trial, _state, ContextEncoder, Encoder
from .sarsa_continuous import trial


def scores(rows, names):
    sample = [rows[name] for name in names]
    return dict(correct=sum(r["selected"] in r["best"] for r in sample), n=len(sample),
                regret=mean(r["regret"] for r in sample),
                returns=sum(r["returns"][r["selected"]] for r in sample))


def evaluate(cases, backend, mixed):
    train = [c for c in cases if c.split == "train" or (mixed and c.split == "mix_train")]
    test = [c for c in cases if c.split in ("validation", "diagnostic", "mix_validation")]
    sample = _state(train[0])
    encoders = {"M2": ContextEncoder(sample, "contextual"),
                "V2": ContextEncoder(sample, "economic_v2")}
    if not mixed:
        encoders["M0"] = Encoder(sample)
    for profile, encoder in encoders.items():
        a, b = [_state(c) for c in test if c.split == "diagnostic"]
        start = perf_counter()
        vectors = [(encoder.state(s), encoder.legal(s)) for s in (a, b)]
        micros = (perf_counter()-start)*5e5
        for seed in (42, 43, 44):
            run = _trial(profile, encoder, train, test, seed, 24, CREDIT, backend=backend)
            results = {}
            for split in ("validation", "diagnostic", "mix_validation"):
                names = [c.name for c in test if c.split == split]
                results[split] = [scores(run[k], names) for k in ("pre", "post")]
            print(json.dumps(dict(profile=profile, mixed=mixed, seed=seed, device=run["device"],
                                  dim=[encoder.state_dim, encoder.action_dim],
                                  distinct=[x != y for x, y in zip(*vectors)], encoder_us=micros,
                                  seconds=run["training_seconds"], vram=run["peak_cuda_bytes"],
                                  metrics=run["metrics"], results=results)), flush=True)


if __name__ == "__main__":
    fixtures = load_cases(mixed=True)
    for backend in ("cpu", "cuda"):
        for mixed in (False, True):
            evaluate(fixtures, backend, mixed)
    for seed in (42, 43, 44):
        print(json.dumps(dict(delay=9, seed=seed, correct=trial(9, False, seed)["post"]["correct"])))
