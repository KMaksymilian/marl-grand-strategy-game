"""Synthetic controls for TD-FALCON. Run as a module from the repository root."""

from itertools import permutations
from random import Random
from statistics import median
from timeit import repeat

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.episodes.transitions import CreditAssignment, Kind, Transition, training_batch

SEEDS = (7, 23, 41, 79, 101)
EPISODES = 600
PAYOFF = dict(zip(permutations("ABC"), (1., .3, .5, .1, .2, .0), strict=True))
ACTIONS = {key: tuple(float(key == k) for k in "ABC") for key in "ABC"}


def legal(history: str):
    return [ACTIONS[k] for k in "BCA" if k not in history]


def state(context: int, history: str):
    # Two padded one-hot slots preserve order, including AB versus BA.
    return ACTIONS["ABC"[context]] + tuple(
        bit for key in history.ljust(2) for bit in ACTIONS.get(key, (0., 0., 0.))
    )


def episode(problem: str, context: int, model: TDFalcon, strategy: CreditAssignment,
            random_policy: Random | None = None):
    horizon = {"A": 1, "B": 1, "C": 2, "D": 3}[problem]
    history = ""
    trace = []
    for _ in range(horizon):
        x = state(context, history)
        options = legal(history)
        if len(options) == 1:
            action = options[0]
        else:
            action = random_policy.choice(options) if random_policy else model.select_action(x, options)
        trace.append((x, action, len(options) == 1))
        history += next(key for key, vector in ACTIONS.items() if vector == action)

    if problem == "A":
        reward = {"A": .1, "B": .4, "C": .9}[history]
    elif problem == "B":
        reward = float(history == "BCA"[context])
    elif problem == "C":
        reward = float(history == "CB")
    else:
        reward = PAYOFF[tuple(history)]

    if model.mode == Mode.TRAIN and random_policy is None:
        # Synthetic vector stand-ins. training_batch treats both fields as opaque.
        steps = []
        for i, (x, action, forced) in enumerate(trace):
            final = i == horizon - 1
            steps.append(Transition(
                "synthetic", 0, "nation", 0, i, x, action,
                None if final else trace[i + 1][0],
                Kind.TERMINAL if final else Kind.COMMAND,
                reward if final else 0., 0. if final else 1., forced,
            ))

        def bootstrap(x):
            used = [x[i:i+3] for i in (3, 6)]
            return max(model.predict_q(x, a) for a in ACTIONS.values() if a not in used)

        for edge in training_batch(tuple(steps), bootstrap, strategy):
            model.learn(edge.state, edge.action, edge.target)
    return reward, history


def control(problem: str, strategy: CreditAssignment, seed: int):
    model = TDFalcon(Config(9, 3, seed=seed, state_vigilance=1.,
                            epsilon_start=.65, epsilon_end=.05, epsilon_steps=EPISODES))
    contexts = 3 if problem == "B" else 1

    def evaluate(rng=None, count=contexts):
        model.mode = Mode.EVAL
        results = [episode(problem, i % contexts, model, strategy, rng) for i in range(count)]
        return sum(r for r, _ in results) / count, "/".join(h for _, h in results[:contexts])

    baseline, _ = evaluate(Random(seed), 300)
    before, initial = evaluate()
    model.mode = Mode.TRAIN
    for i in range(EPISODES):
        episode(problem, i % contexts, model, strategy)
    after, learned = evaluate()
    n = model.get_metrics()["categories"]
    print(f"| {problem} | {strategy.name} | {seed} | {baseline:.3f} | {before:.3f} "
          f"| {after:.3f} | {initial} -> {learned} | {n} |")


def benchmark():
    print("\n| Kategorie | Predykcja [us] | Uczenie [us] |\n|---:|---:|---:|")
    for n in (1, 10, 100, 500):
        model = TDFalcon(Config(1, 1, state_vigilance=1., seed=7))
        for i in range(n):
            model.learn((i / n,), (1.,), .5)
        assert model.get_metrics()["categories"] == n

        def measure(fn):
            return median(repeat(fn, number=20, repeat=5)) * 1e6 / 20

        predict = measure(lambda: model.predict_q((0.,), (1.,)))
        learn = measure(lambda: model.learn((0.,), (1.,), .5))
        print(f"| {n} | {predict:.1f} | {learn:.1f} |")


if __name__ == "__main__":
    print("| Problem | Strategia | Seed | Losowa | Przed | Po | Akcje przed -> po | Kategorie |")
    print("|---|---|---:|---:|---:|---:|---|---:|")
    for name in "ABCD":
        # This historical comparison only consumes frozen targets.
        strategies = ((CreditAssignment.TURN_RETURN, CreditAssignment.ONE_STEP_TD)
                      if name == "D" else (CreditAssignment.ONE_STEP_TD,))
        for assignment in strategies:
            for run_seed in SEEDS:
                control(name, assignment, run_seed)
    benchmark()

