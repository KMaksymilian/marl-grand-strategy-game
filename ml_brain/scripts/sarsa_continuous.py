"""Controlled delayed cash flow probe, independent of the Rust economy and M0/M2."""

import argparse
import json
from itertools import product
from pathlib import Path
from random import Random

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.training.rewards import Reward
from ml_brain.training.transitions import Discount, settle
from ml_brain.policies.candidates import CandidateStage
from ml_brain.encoding.rl.numeric import Head, Selection
from ml_brain.policies.sequential import Decision, DecisionState
from ml_brain.training.td_online import TDFalconLearner


ORDERS = (("construct", "upgrade"), ("upgrade", "construct"))
TRAIN = (500, 502)
HELD_OUT = (499, 501, 503)
MARKETS = ((4, 2), (2, 4), (3, 3))


class ProbeEncoder:
    """Prices, clock, stock and outstanding contract. No return or candidate rank."""

    state_dim = 5
    action_dim = 1

    def state(self, state):
        row = json.loads(state.observation)
        return (*[p/4 for p in row["prices"]], row["turn"]/10,
                row["stock"]/1000, row["contract"])

    def action(self, state, index):
        name = state.head.stage.options[state.head.local_index(index)]
        return (ORDERS[0].index(name),)

    def legal(self, state):
        return tuple(self.action(state, index) for index in state.head.valid_indices)


def opening(prices, stock, order, turn=0, contract=.5):
    observation = json.dumps(dict(prices=prices, stock=stock, turn=turn, contract=contract))
    head = Head(CandidateStage("type", order))
    return DecisionState("settlement", 1, observation, "{}", head, 1, None)


def evaluate(learner):
    learner.model.mode = Mode.EVAL
    rows = []
    for prices, stock, order in product(MARKETS, HELD_OUT, ORDERS):
        state = opening(prices, stock, order)
        index = learner.select_action(state)
        chosen = order[state.head.local_index(index)]
        vector = learner.encoder.state(state)
        values = {name: learner.scale.decode(learner.model.predict_q(vector, (i,)))
                  for i, name in enumerate(ORDERS[0])}
        rows.append(dict(prices=prices, stock=stock, order=order, chosen=chosen, q=values,
                         correct=prices[ORDERS[0].index(chosen)] == max(prices)))
    learner.model.mode = Mode.TRAIN
    return dict(correct=sum(row["correct"] for row in rows if row["prices"][0] != row["prices"][1]),
                controls_tied=sum(row["q"]["construct"] == row["q"]["upgrade"]
                                  for row in rows if row["prices"][0] == row["prices"][1]),
                rows=rows)


def trial(delay, balanced=True, seed=42, repeats=4):
    rng = Random(seed)
    events = []
    model = TDFalcon(Config(5, 1, state_vigilance=.999, action_vigilance=.999, seed=seed))
    learner = TDFalconLearner(model, ProbeEncoder(), emit=events.append, trace=True)
    pre = evaluate(learner)
    coverage = {str(prices): [0, 0] for prices in MARKETS}
    examples = {}
    # Stratify the initial behavior policy to remove under-exploration as a confound.
    # In the separate online arm, every choice uses the ordinary epsilon schedule.
    schedules = list(product(MARKETS, TRAIN, range(2)))
    for repeat in range(repeats):
        rng.shuffle(schedules)
        for number, (prices, stock, scheduled) in enumerate(schedules):
            episode = f"{repeat}/{number}"
            events.clear()
            state = opening(prices, stock, rng.choice(ORDERS))
            actions = []
            for t in range(delay+1):
                if t == 0 and balanced:
                    index = state.head.valid_indices[state.head.stage.options.index(ORDERS[0][scheduled])]
                else:
                    index = learner.select_action(state)
                decision = Decision(state, Selection(state.head, index), False)
                actions.append(decision.raw_value)
                if t == 0:
                    contract = ORDERS[0].index(actions[0])
                    coverage[str(prices)][contract] += 1
                following = None if t == delay else opening(
                    prices, stock, rng.choice(ORDERS), t+1, contract)
                # Synthetic contract settles at maturity. Later choices have zero cash flow.
                cash = prices[contract] - 3 if following is None else 0
                packet = settle(episode, t, ("settlement", 1), (decision,), state,
                                following, Reward(cash, (), "probe"), (), Discount())
                learner.learn_trajectory(packet)
                state = following
            if str(cash) not in examples:
                updates = [{key: value for key, value in e.items() if key != "learn_ns"}
                           for e in events if e["event"] == "update"]
                examples[str(cash)] = dict(episode=episode, prices=prices, stock=stock,
                                           actions=actions, updates=updates)
    return dict(delay=delay, balanced=balanced, seed=seed, repeats=repeats, pre=pre,
                post=evaluate(learner), coverage=coverage, examples=examples,
                metrics=model.get_metrics())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("target/sarsa-continuous.json"))
    args = parser.parse_args()
    trials = [trial(delay, balanced) for balanced, delay in product((True, False), (2, 5, 9))]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(trials, indent=2, allow_nan=False), encoding="utf-8")
    for run in trials:
        print(run["delay"], "balanced" if run["balanced"] else "online",
              run["pre"]["correct"], "->", run["post"]["correct"], "/ 12",
              "ties", run["post"]["controls_tied"], "/ 6", run["coverage"])


if __name__ == "__main__":
    main()
