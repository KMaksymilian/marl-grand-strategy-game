"""Controlled representation probes. No simulator return is estimated."""
import argparse
from dataclasses import replace
import json
from itertools import product
from random import Random
from statistics import mean

from .benchmark_encoder import collect, SCENARIO
from ..environment import DualRoleEnvironment
from ..episodes.sequential import _start
from ..algorithms.td_falcon import Config, Mode, TDFalcon
from ..algorithms.td_falcon.art import complement, match
from ..policies.encoder import Encoder as Baseline
from ..policies.encoding import Encoder, Profile
from ..policies.numeric import Head, Selection
from ..policies.candidates import CandidateStage

SEEDS = (7, 42, 137)


def cases(side):
    # Synthetic rule at a real Wood side head. Swap Bread to hold total stock fixed.
    for offset in (0, 1):
        for wood in (100, 200, 1400, 1500):
            obs = json.loads(side.observation)
            obs["inventory"].update(stored={"Wood": wood + offset, "Bread": 1600 - wood - offset},
                                    stored_total=1600)
            obs["population"] += offset
            yield replace(side, observation=json.dumps(obs, sort_keys=True),
                          actor_id=side.actor_id + offset), int(wood >= 800)


def probe(rows, enc, rho, seed, action_rho):
    model = TDFalcon(Config(enc.state_dim, enc.action_dim, state_vigilance=rho, action_vigilance=action_rho, seed=seed))
    train = list(range(4))
    Random(seed).shuffle(train)
    for i in train:
        s, actions, label = rows[i]
        for j, a in enumerate(actions):
            model.learn(s, a, float(j == label))
    model.mode = Mode.EVAL
    predictions = [model.select_index(s, actions) for s, actions, _ in rows]
    winners = [model._lookup(s, actions[0])[2] for s, actions, _ in rows]
    merges = splits = misses = 0
    for i in range(4, 8):
        for j in train:
            if None in (winners[i], winners[j]):
                misses += 1
            elif rows[i][2] == rows[j][2]:
                splits += winners[i] != winners[j]
            else:
                merges += winners[i] == winners[j]
    correct = [int(p == row[2]) for p, row in zip(predictions, rows)]
    return dict(seed=seed, action_rho=action_rho, rho=rho, categories=len(model._nodes), train=mean(correct[:4]),
                held_out=mean(correct[4:]), winners_first=winners, false_merges=merges,
                splits=splits, unmatched_pairs=misses, order=train)


def distances(rows):
    for i, (s, _, label) in enumerate(rows):
        for j, (t, _, other) in enumerate(rows[:i]):
            yield dict(pair=[i, j], similar=label == other, collision=s == t,
                       l1=sum(abs(x-y) for x, y in zip(s, t)),
                       match=match(complement(s), complement(t)))


def transfer(enc, units):
    units = replace(units, head=Head(CandidateStage("units", range(1, 101))))
    s = enc.state(units)
    a, b = (enc.action(units, i) for i in (29, 30))
    for rho in (0.90, 0.99, 0.999, 1.0):
        model = TDFalcon(Config(enc.state_dim, enc.action_dim, action_vigilance=rho))
        model.learn(s, a, 1.)
        yield dict(action_rho=rho, match=match(complement(a), complement(b)),
                   q30=model.predict_q(s, a), q31=model.predict_q(s, b),
                   winner31=model._lookup(s, b)[2])


def history_probe(enc, side):
    # All words of length six over three completed command types.
    head = Head(CandidateStage("type", ("construct", "upgrade", "demolish")))
    choices = [Selection(head, i) for i in head.valid_indices]
    states = [enc.state(replace(side, head=head, history=word))
              for word in product(choices, repeat=6)]
    amount = Head(CandidateStage("units", range(8)))
    pairs = [enc.state(replace(side, head=head, history=(Selection(amount, i), Selection(amount, j))))
             for i, j in product(range(8), repeat=2)]
    triples = [enc.state(replace(side, head=head, history=tuple(Selection(amount, i) for i in word)))
               for word in product(range(8), repeat=3)]
    return dict(quantity_triples=len(triples), triple_lost=len(triples) - len(set(triples)),
                words=len(states), lost=len(states) - len(set(states)),
                quantity_pairs=len(pairs), quantity_lost=len(pairs) - len(set(pairs)))


def nations(opening):
    # A synthetic threshold rule. Both actions are offered at every positive balance.
    head = Head(CandidateStage("type", ("stop", "subsidize")))
    for offset in (0, 1):
        for funds in (10, 20, 200, 300):
            obs = json.loads(opening.observation)
            obs["treasury"] = funds + offset
            for town in obs["settlements"]:
                town["population"] += offset
            yield replace(opening, head=head, observation=json.dumps(obs, sort_keys=True),
                          available_gold=obs["treasury"]), int(funds >= 100)


def evaluate(enc, samples):
    rows = [(enc.state(s), enc.legal(s), label) for s, label in samples]
    return dict(pairs=list(distances(rows)),
                runs=[probe(rows, enc, rho, seed, ar)
                      for rho in (.75, .90, .95, .99, .999, 1.)
                      for seed in SEEDS for ar in (1., .999)])


def experiment(bridge):
    pairs, _, stages = collect(bridge)
    side = pairs[0][0]
    assert side.history[-1].value == "Wood"
    profiles = {"v1": Baseline(), "detailed": Encoder(side, Profile("detailed"))}
    for levels in (None, 16, 64):
        profiles[f"compact-{levels or 'continuous'}"] = Encoder(side, Profile("compact", levels))
    with DualRoleEnvironment(bridge, SCENARIO, command_limit=10) as env:
        turn = env.reset(SEEDS[0])
    nation = _start(turn, ("nation", next(iter(turn.nation_observations))))
    result = {}
    for name, enc in profiles.items():
        other = Baseline() if name == "v1" else Encoder(nation, enc.profile)
        result[name] = dict(history=history_probe(enc, side),
                            numeric=list(transfer(enc, stages["units"])),
                            nation=evaluate(other, nations(nation)),
                            settlement=evaluate(enc, cases(side)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True)
    print(json.dumps(experiment(parser.parse_args().bridge), indent=1))
