"""Evaluate placement with actual Rust construction, staffing and SettlementReward."""
import json
import os
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile

from .. import DualRoleEnvironment
from ..algorithms.td_falcon import Config, Mode, Scale, TDFalcon
from ..contracts import SettlementDecision, TurnRequest
from ..episodes.rewards import RewardContext, SettlementReward
from ..policies.candidates import CandidateStage
from ..policies.encoding.contextual import ContextEncoder
from ..policies.numeric import Head, Selection
from ..policies.sequential import DecisionState
from ..policies.sites import rank

KIND = "logging_camp"


def scenario(n, reverse):
    return f"""seed = 42
turn_limit = 10
rules_directory = ".."
[map]
kind = "authored"
province_rows = [{[0]*n+[1]}]
elevation = 0.5
moisture = 0.55
[[settlements]]
province = 0
capital = {{ x = {n-1 if reverse else 0}, y = 0 }}
gold = 50000
[settlements.start]
population = 100
warehouse_capacity = 50000
materials = {{ wood = 4000, grain = 250, bread = 10, beer = 60 }}
[[settlements]]
province = 1
capital = {{ x = {n}, y = 0 }}
gold = 2000
[settlements.start]
population = 100
warehouse_capacity = 50000
materials = {{ wood = 10000 }}
"""


def outcomes(n, reverse):
    with NamedTemporaryFile("w", suffix=".toml", dir="target", delete=False) as file:
        file.write(scenario(n, reverse))
    path = Path(file.name)
    try:
        bridge = os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")
        with DualRoleEnvironment(bridge, path, command_limit=1, economic_context=True) as env:
            opening = env.reset(42)
            obs = opening.settlement_observations[0]
            rows = opening.decision_contract.settlements[0]
            sites = next(g["sites"] for g in rows["construct"] if g["building_type"] == KIND)
            returns = {}
            for i in sites:
                env.reset(42)
                before = obs
                total = 0.
                for t in range(5):
                    actions = []
                    if t == 0:
                        actions = [dict(type="construct", building_type=KIND,
                                        position=obs["territory"][i]["position"])]
                    if t == 1:
                        actions = [dict(type="set_building_workers", workers=15,
                                        building_id=before["buildings"][0]["building_id"])]
                    result = env.step(TurnRequest(t, [], [SettlementDecision(0, actions)]))
                    after = result.state.settlement_observations[0]
                    applied = result.settlement_decisions[0].results
                    if any(r["outcome"]["status"] != "applied" for r in applied):
                        raise RuntimeError(applied)
                    total += .99**t * SettlementReward()(RewardContext(
                        "settlement", 0, obs, before, after, applied, False, False)).value
                    before = after
                returns[i] = total
            return obs, rows, returns
    finally:
        path.unlink()


def state(data, options):
    obs, rows, _ = data
    history = tuple(Selection(head, head.valid_indices[0])
                    for k, v in (("type", "construct"), ("building_type", KIND)) for head in [Head(CandidateStage(k, (v,)))])
    return DecisionState("settlement", 0, json.dumps(obs), json.dumps(rows),
                         Head(CandidateStage("site", tuple(options))), 1, 10, history=history)


def compare(train, test, profile, backend, seed):
    obs, _, returns = test
    sample = state(train, train[2])
    enc = ContextEncoder(sample, profile)
    model = TDFalcon(Config(enc.state_dim, enc.action_dim, backend=backend, seed=seed,
                            state_vigilance=.999, action_vigilance=.999))
    rng = Random(seed)
    options = list(returns)
    rng.shuffle(options)
    top = rank(obs, KIND, options, 8)
    full = state(test, options)
    model.mode = Mode.EVAL
    before = options[enc.select_index(model, full)]
    model.mode = Mode.TRAIN
    order = list(train[2])
    for _ in range(4):
        rng.shuffle(order)
        for i in order:
            model.learn(enc.state(sample), enc.action(sample, sample.head.stage.options.index(i)),
                        Scale(100).encode(train[2][i]))
    model.mode = Mode.EVAL
    best = max(returns.values())
    vectors = enc.legal(full)
    choices = {"random": rng.choice(options), "rank": top[0], "before": before}
    for key, ids in (("full", options), ("reverse", options[::-1]), ("top", top)):
        choices[key] = ids[enc.select_index(model, state(test, ids))]
    return dict(random_expected_accuracy=sum(x == best for x in returns.values()) / len(returns),
                seed=seed, profile=profile, device=str(model._memory.rows.device),
                dims=[enc.state_dim, enc.action_dim], legal=len(options), retained=len(top),
                lost_best=sum(returns[i] == best and i not in top for i in options),
                coverage=any(returns[i] == best for i in top), best=best,
                duplicates=1-len(set(vectors))/len(vectors), metrics=model.get_metrics(),
                regret={k: best-returns[v] for k, v in choices.items()}, choices=choices)


if __name__ == "__main__":
    import torch

    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--fields", type=int, default=33)
    train, test = outcomes(32, False), outcomes(parser.parse_args().fields, True)
    for backend in (("cpu", "cuda") if torch.cuda.is_available() else ("cpu",)):
        for seed in (42, 43, 44):
            for profile in ("contextual", "economic_v2"):
                print(json.dumps(compare(train, test, profile, backend, seed)), flush=True)
