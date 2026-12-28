"""Two equidistant markets. Observe by caravan, then replay each real Rust sale."""
import json
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from ..algorithms.td_falcon import Config, Mode, Scale, TDFalcon
from ..contracts import SettlementDecision, TurnRequest
from ..environment import DualRoleEnvironment
from ..episodes.rewards import RewardContext, SettlementReward
from ..policies.candidates import CandidateStage
from ..policies.encoding.contextual import ContextEncoder
from ..policies.numeric import Head, Selection
from ..policies.sequential import DecisionState
from ..policies.trade import opportunities


def scenario():
    return f"""seed = 42
turn_limit = 50
rules_directory = "{Path.cwd().as_posix()}"
[map]
kind = "authored"
province_rows = [[1,1,1,0,0,0,2,2,2],[1,1,1,0,0,0,2,2,2]]
elevation = 0.5
moisture = 0.45
""" + "".join(f"""
[[settlements]]
province = {i}
capital = {{ x = {x}, y = 0 }}
gold = 5000
[settlements.start]
population = 80
warehouse_capacity = 5000
materials = {{ wood = 2000, steel = 100 }}
""" for i, x in enumerate((4, 1, 7)))


def execute(env, prices, volumes, partner, age=0):
    state = env.reset(42)
    def advance(*actors):
        nonlocal state
        result = env.step(TurnRequest(state.turn, (), actors))
        for actor in result.settlement_decisions:
            for row in actor.results:
                assert row["outcome"]["status"] == "applied", row
        state = result.state
        return state.settlement_observations[0]

    def shipment(receiver, units):
        return dict(type="order_caravan", receiver_id=receiver,
                    offers=[dict(resource="Steel", side="sell", units=units, price_per_unit=1)])

    markets = [SettlementDecision(i, [dict(type="publish_market_offers",
               offers=[dict(resource="Steel", side="buy", units=v, price_per_unit=p)])])
               for i, (p, v) in enumerate(zip(prices, volumes), 1)]
    advance(*markets, SettlementDecision(0, [shipment(1, 1), shipment(2, 1)]))
    for _ in range(3+age):
        opening = advance()
    assert len(opening["trade"]["known_markets"]) == 2, opening["trade"]
    before = opening
    total = 0.
    for t in range(4):
        after = advance(SettlementDecision(0, [shipment(partner, 8)])) if t == 0 else advance()
        total += .99**t * SettlementReward()(RewardContext(
            "settlement", 0, opening, before, after, (), False, False)).value
        before = after
    return opening, total


def cases():
    with TemporaryDirectory() as folder:
        path = Path(folder) / "trade.toml"
        path.write_text(scenario(), encoding="utf8")
        with DualRoleEnvironment(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe"),
                                 path, command_limit=4, economic_context=True) as env:
            for prices, units, age in [((3, 9), (12, 12), 0), ((13, 5), (3, 15), 1),
                                       ((9, 3), (12, 12), 0), ((5, 13), (15, 3), 1),
                                       ((11, 3), (15, 12), 1), ((5, 15), (15, 3), 0)]:
                rows = [execute(env, prices, units, i, age) for i in (1, 2)]
                assert rows[0][0] == rows[1][0]
                yield rows[0][0], tuple(r[1] for r in rows), prices


def cursor(obs, profile):
    command = Head(CandidateStage("type", ("order_caravan",)))
    old = profile == "contextual"
    # Preserve the same partner order in both arms to rule out ranking shortcuts.
    options = (1, 2) if old else tuple(sorted(opportunities(obs, [(i, "Steel", "sell") for i in (1, 2)], 12)))
    return DecisionState("settlement", 0, json.dumps(obs), "{}",
                         Head(CandidateStage("receiver_id" if old else "opportunity", options)),
                         1, None, history=(Selection(command, command.valid_indices[0]),))


def trial(rows, seed, backend, profile):
    states = [cursor(o, profile) for o, _, _ in rows]
    encoder = ContextEncoder(states[0], profile)
    model = TDFalcon(Config(encoder.state_dim, encoder.action_dim, seed=seed, backend=backend,
                           state_vigilance=.999, action_vigilance=.999))
    vectors = [(encoder.state(s), encoder.legal(s)) for s in states]
    def evaluation():
        model.mode = Mode.EVAL
        return [model.select_index(s, a) for s, a in vectors]
    pre = evaluation()
    model.mode = Mode.TRAIN
    rng = Random(seed)
    for _ in range(24):
        actions = [0, 1]
        rng.shuffle(actions)
        for i in range(2):
            s, a = vectors[i]
            for j in actions:
                model.learn(s, a[j], Scale(100).encode(rows[i][1][j]))
    post = evaluation()
    reversed_order = [1-model.select_index(s, a[::-1]) for s, a in vectors]
    return dict(pre=pre, post=post, reversed_order=reversed_order, device=str(model._memory.rows.device),
                collisions=sum(a[0] == a[1] for s, a in vectors),
                metrics=model.get_metrics())


if __name__ == "__main__":
    import torch

    data = list(cases())
    print(json.dumps(dict(returns=[r for _, r, _ in data],
                          price=[int(p[1] > p[0]) for _, _, p in data],
                          random=[[Random(seed+i).randrange(2) for i in range(6)] for seed in (42,43,44)])))
    for backend in ("cpu", "cuda") if torch.cuda.is_available() else ("cpu",):
        for seed in (42, 43, 44):
            for profile in ("contextual", "economic_v2"):
                print(json.dumps(dict(profile=profile, seed=seed, **trial(data, seed, backend, profile))))
