"""Profile reference scoring and batch scoring on real opening vectors."""
import argparse
import json
from itertools import cycle, islice
from math import fsum
from random import Random

from .semantic_benchmark import (Category, Config, DecisionContext, DomainConfig,
                                 DualRoleEnvironment, Encoder, Mode, Profile, SCENARIO,
                                 SEED, TDFalcon, build_packet, category_bytes,
                                 complement, measure)


def opening(turn, role):
    actor, obs = next(iter(getattr(turn, role + "_observations").items()))
    contract = turn.decision_contract
    ctx = DecisionContext(turn.turn, actor, role, getattr(turn, role + "_action_types"),
                          0, float("inf"), contract.command_limit,
                          getattr(contract, role + "s")[actor], contract.version)
    _, steps = build_packet(obs, ctx, turn.turn_limit - turn.turn,
                            lambda s: s.head.valid_indices[s.head.stage.options.index("stop")],
                            domains=DomainConfig(16))
    state = steps[0].state
    enc = Encoder(state, Profile("compact"))
    return enc.state(state), enc.legal(state)


def profile(turn, role, repeats):
    x, legal = opening(turn, role)
    a = legal[0]
    rng = Random(SEED)
    model = TDFalcon(Config(len(x), len(a), state_vigilance=.999,
                            action_vigilance=.999), Mode.EVAL)
    s = complement(x)

    def time(fn):
        return measure(fn, repeats)

    for size in (1, 10, 100, 500, 1000):
        while len(model._nodes) < size:
            point = x if not model._nodes else tuple(rng.random() for _ in x)
            model._nodes.append(Category(complement(point), complement(rng.choice(legal)),
                                         (.75, .25)))
        nodes = model._nodes

        costs = dict(predict=time(lambda: model.predict_q(x, a)),
                     complement=time(lambda: complement(x)),
                     overlap=time(lambda: [fsum(map(min, s, n.state)) for n in nodes]),
                     norms=time(lambda: [fsum(n.state) for n in nodes]),
                     iterate=time(lambda: [n.state for n in nodes]))
        model.mode = Mode.TRAIN
        first = nodes[0]
        chosen = next(v for v in legal if complement(v) == first.action)

        def learn():
            model.learn(x, chosen, .6)
            nodes[0] = first

        costs["learn"] = time(learn)
        model.mode = Mode.EVAL
        before = category_bytes(nodes)
        for width in (2, 8, 16, 32, 64):
            actions = tuple(islice(cycle(legal), width))

            def reference():
                return tuple(model.predict_q(x, v) for v in actions)

            def select_reference():
                q = reference()
                return q.index(max(q))

            assert reference() == model.score_actions(x, actions)
            assert select_reference() == model.select_index(x, actions)
            yield dict(role=role, categories=size, candidates=width, **costs,
                       before=time(select_reference),
                       after=time(lambda: model.select_index(x, actions)),
                       maximum=time(lambda: max(model.score_actions(x, actions))),
                       bytes_before=before, bytes_after=category_bytes(nodes))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    with DualRoleEnvironment(args.bridge, SCENARIO, command_limit=3) as env:
        turn = env.reset(SEED)
    print(json.dumps([row for role in ("settlement", "nation")
                      for row in profile(turn, role, args.repeats)], indent=1))


if __name__ == "__main__":
    main()
