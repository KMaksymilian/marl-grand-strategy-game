"""Paired TD-FALCON runs over controlled two-turn storage replays."""

import json
from collections import Counter
from dataclasses import asdict
from math import isclose
from random import Random
from time import perf_counter

import torch

from ml_brain.algorithms.td_falcon import Config, Mode, Scale, TDFalcon
from ml_brain.episodes.transitions import CreditAssignment, Discount, settle, training_batch
from ml_brain.policies.encoding import Encoder
from ml_brain.policies.encoding.contextual import ContextEncoder
from ml_brain.policies.numeric import Selection
from ml_brain.policies.sequential import Decision
from ml_brain.policies.td_online import TDFalconLearner


PRIORITIES = ("Bread", "Stone")
DISCOUNT = Discount()
SCALE = Scale(100)
CREDIT = CreditAssignment.SARSA_LAMBDA


def _choice(variant):
    choices = [decision for decision in variant.trace if not decision.forced]
    if len(choices) != 1 or choices[0].state.head.stage.parameter != "resource":
        raise ValueError("expected one voluntary storage priority")
    return choices[0]


def _state(case):
    bread, stone = (_choice(case.variants[priority]) for priority in PRIORITIES)
    if (bread.state != stone.state or set(bread.state.head.stage.options) != set(PRIORITIES)
            or (bread.raw_value, stone.raw_value) != PRIORITIES):
        raise ValueError(f"{case.name}: priorities must share the same two-option head")
    return bread.state


def _edges(case, priority, episode):
    variant = case.variants[priority]
    start = variant.opening
    following = variant.following
    actor = start.role, start.actor_id
    turn = json.loads(start.observation)["turn"]
    next_turn = json.loads(following.observation)["turn"]
    first = settle(
        episode, turn, actor, variant.trace, start, following, variant.feedback[0], (), DISCOUNT,
    )
    if following.head.stage.options != ("stop",) or len(following.head.valid_indices) != 1:
        raise ValueError(f"{case.name}: the second turn must have only forced STOP")
    stop = Decision(following, Selection(following.head, following.head.valid_indices[0]), True)
    second = settle(
        episode, next_turn, actor, (stop,), following, None, variant.feedback[1], (), DISCOUNT,
    )
    return first, second


def _turn_return(learner, case, priority, episode):
    first, second = _edges(case, priority, episode)
    if training_batch(second, learner.max_q, CreditAssignment.TURN_RETURN):
        raise AssertionError("a forced-only second turn produced an update")
    selected = training_batch(first, learner.max_q, CreditAssignment.TURN_RETURN)
    if len(selected) != 1:
        raise AssertionError("expected one TURN_RETURN update")
    return selected


def _scores(learner, case, credit):
    state = _state(case)
    encoder = learner.encoder
    vector = encoder.state(state)
    results = {}
    for priority in PRIORITIES:
        decision = _choice(case.variants[priority])
        action = encoder.action(state, decision.action.index)
        category, state_match, action_match, q = learner.model.inspect_action(vector, action)
        # Only the diagnostic probe knows the counterfactual return. In this
        # fixture there are no other voluntary choices before termination.
        target = (case.variants[priority].returns if credit == CreditAssignment.SARSA_LAMBDA
                  else _turn_return(learner, case, priority, "probe")[0].target)
        results[priority] = {
            "action": action,
            "q": q,
            "category": category,
            "state_match": state_match,
            "action_match": action_match,
            "td_target": target,
            "encoded_target": SCALE.encode(target),
        }
    return results


def _quality(case, priority):
    returns = {name: variant.returns for name, variant in case.variants.items()}
    best_return = max(returns.values())
    return {
        "selected": priority,
        "best": [name for name, value in returns.items() if isclose(value, best_return, abs_tol=1e-12)],
        "returns": returns,
        "regret": best_return - returns[priority],
    }


def _evaluate(learner, cases, credit):
    model = learner.model
    model.mode = Mode.EVAL
    before = model.get_metrics()
    rows = {}
    for case in cases:
        state = _state(case)
        source = learner.select_action(state)
        priority = state.head.stage.options[state.head.local_index(source)]
        rows[case.name] = {**_quality(case, priority), "scores": _scores(learner, case, credit)}
    if before != model.get_metrics() or model.epsilon:
        raise AssertionError("frozen EVAL mutated the model")
    return rows


def _trial(profile, encoder, train, evaluation, seed, repeats, credit, *, coverage=False, backend="cuda"):
    config = Config(
        encoder.state_dim, encoder.action_dim, seed=seed, state_vigilance=.999,
        action_vigilance=.999, backend=backend, device="cuda:0" if backend == "cuda" else "cpu",
    )
    model = TDFalcon(config)
    device = model._memory.rows.device
    if device.type != backend:
        raise AssertionError(f"{profile} ART memory is on {device}")
    events = []
    learner = TDFalconLearner(model, encoder, SCALE, emit=events.append)
    pre = _evaluate(learner, evaluation, credit)
    openings = {case.name: _scores(learner, case, credit) for case in train}
    model.mode = Mode.TRAIN
    rng = Random(seed)
    counts = {case.name: Counter(dict.fromkeys(PRIORITIES, 0)) for case in train}
    updates = []
    events.clear()
    if backend == "cuda":
        torch.cuda.synchronize(device)
        torch.cuda.reset_peak_memory_stats(device)
    start = perf_counter()
    for repeat in range(repeats):
        order = list(train)
        rng.shuffle(order)
        for case in order:
            episode = f"{profile}/{seed}/{repeat}/{case.name}"
            learner.reset_episode(episode, seed, Mode.TRAIN)
            state = _state(case)
            if coverage:
                # Alternate priorities per opening while preserving the update budget.
                priority = PRIORITIES[repeat % len(PRIORITIES)]
            else:
                source = learner.select_action(state)
                priority = state.head.stage.options[state.head.local_index(source)]
            packets = (_edges(case, priority, episode) if credit == CreditAssignment.SARSA_LAMBDA
                       else (_turn_return(learner, case, priority, episode),))
            for steps in packets:
                for step in steps:
                    learner.observe_transition(step)
                learner.learn_trajectory(steps)
            counts[case.name][priority] += 1
            event = events[-1]
            if event["event"] != "update":
                raise AssertionError("missing ordinary TD update")
            updates.append({"case": case.name, "priority": priority, **{
                key: value for key, value in event.items() if key not in ("event", "learn_ns")
            }})
            events.clear()
    if backend == "cuda":
        torch.cuda.synchronize(device)
    elapsed = perf_counter() - start
    metrics = model.get_metrics()
    budget = len(train) * repeats
    if len(updates) != budget or metrics["updates"] != budget:
        raise AssertionError("the trial exceeded or missed its update budget")
    return {
        "profile": profile,
        "training_seconds": elapsed,
        "peak_cuda_bytes": torch.cuda.max_memory_allocated(device) if backend == "cuda" else 0,
        "config": asdict(config),
        "device": str(device),
        "coverage": "alternating_diagnostic" if coverage else "online",
        "pre": pre,
        "post": _evaluate(learner, evaluation, credit),
        "train_pre": openings,
        "train_post": {case.name: _scores(learner, case, credit) for case in train},
        "train_counts": {name: dict(counter) for name, counter in counts.items()},
        "train_totals": dict(sum(counts.values(), Counter())),
        "metrics": metrics,
        "updates": updates,
    }


def run(cases, seed, repeats, credit=CREDIT):
    """Train and evaluate equal-budget M0 and M2 models on CUDA."""
    credit = CreditAssignment(credit)
    if credit not in (CreditAssignment.TURN_RETURN, CreditAssignment.SARSA_LAMBDA):
        raise ValueError("unsupported B.5B credit assignment")
    if repeats < 2:
        raise ValueError("at least two repetitions are required for matched coverage")
    train = tuple(case for case in cases if case.split == "train")
    evaluation = tuple(case for case in cases if case.split != "train")
    if not train or not evaluation:
        raise ValueError("expected both training and evaluation states")
    sample = _state(train[0])
    encoders = {
        "M0": Encoder(sample),
        "M2": ContextEncoder(sample, "contextual"),
    }
    online = {name: _trial(name, encoder, train, evaluation, seed, repeats, credit)
              for name, encoder in encoders.items()}
    missing = any(
        0 in count.values() for result in online.values() for count in result["train_counts"].values()
    )
    diagnostic = {
        name: _trial(name, encoder, train, evaluation, seed, repeats, credit, coverage=True)
        for name, encoder in encoders.items()
    } if missing else {}
    return {
        "seed": seed,
        "repeats": repeats,
        "discount": asdict(DISCOUNT),
        "scale": SCALE.bound,
        "credit_assignment": credit.value,
        "cuda": {"device": torch.cuda.get_device_name(0), "torch": torch.__version__,
                 "runtime": torch.version.cuda},
        "action_features": {name: encoder.action_names for name, encoder in encoders.items()},
        "fixed_bread": {case.name: _quality(case, "Bread") for case in evaluation},
        "online": online,
        "diagnostic": diagnostic,
    }
