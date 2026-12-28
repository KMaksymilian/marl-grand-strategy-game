"""Reversal probe with repeated decisions, delayed cash and a forced suffix."""
import json
from contextlib import nullcontext
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, TDFalcon, model
from ml_brain.episodes.rewards import Reward
from ml_brain.episodes.transitions import Discount, settle
from ml_brain.policies.numeric import Selection
from ml_brain.policies.sequential import Decision
from ml_brain.policies.td_online import TDFalconLearner
from ml_brain.scripts.sarsa_continuous import ORDERS, ProbeEncoder, opening


def _legacy(q, delta, alpha, weight):
    return max(0., min(1., q + alpha * (1-q) * delta * weight))


def trial(backend, seed, legacy=False, repeats=32, resume=True):
    """Replay balanced batches of eight identical orders at a common unit margin."""
    rng = Random(seed)
    encoder = ProbeEncoder()
    state = opening((3, 3), 500, ORDERS[0])
    stop = opening((3, 3), 500, ("stop",), 1)
    forced = Decision(stop, Selection(stop.head, stop.head.valid_indices[0]), True)
    art = TDFalcon(Config(encoder.state_dim, encoder.action_dim, backend=backend, seed=seed))
    events = []
    stages = []
    start = perf_counter()
    # Replay the baseline formula only inside this single-process experiment.
    with patch.object(model, "_bounded_step", _legacy) if legacy else nullcontext():
        for winner in (0, 1):
            if winner and resume:
                with TemporaryDirectory() as tmp:
                    checkpoint = Path(tmp) / "probe.json"
                    art.save(checkpoint)
                    art = TDFalcon.load(checkpoint)
            learner = TDFalconLearner(art, encoder, emit=events.append)
            correct = reward = regret = 0
            for episode in range(2*repeats):
                if episode % 2 == 0:
                    first = rng.randrange(2)
                action = first ^ (episode % 2)
                scores = art.score_actions(encoder.state(state), encoder.legal(state))
                greedy = scores.index(max(scores))
                correct += greedy == winner
                reward += 80 if greedy == winner else -80
                regret += 0 if greedy == winner else 160
                choice = Decision(state, Selection(state.head, state.head.valid_indices[action]), False)
                key = f"{winner}/{episode}"
                cash = 8 * (10 if action == winner else -10)
                learner.learn_trajectory(settle(
                    key, 0, ("settlement", 1), (choice,)*8, state, stop,
                    Reward(0, (), "probe"), (), Discount(), truncated=True))
                learner.learn_trajectory(settle(
                    key, 1, ("settlement", 1), (forced,), stop, None,
                    Reward(cash, (), "probe"), (), Discount()))
            q = art.score_actions(encoder.state(state), encoder.legal(state))
            stages.append(dict(q=q, winner=winner, choice=q.index(max(q)),
                               greedy_accuracy=correct/(2*repeats), greedy_reward=reward,
                               greedy_discounted_return=.99*reward, greedy_regret=regret,
                               saturation_share=art.get_metrics()["saturation_share"]))
    changes = [e["change"] for e in events]
    return dict(legacy=legacy, seed=seed, stages=stages, seconds=perf_counter()-start,
                device=str(art._memory.value.device) if art._memory is not None else "python",
                metrics=art.get_metrics(), corrections=sum(x > 0 for x in changes),
                max_change=max(changes), mean_change=sum(changes)/len(changes),
                historical_visits=sum(e["historical_updates"] for e in events),
                max_trace=max(e["active_trace_count"] for e in events),
                mean_update_us=sum(e["learn_ns"] for e in events)/len(events)/1000)


if __name__ == "__main__":
    import torch

    for backend in (("cpu", "cuda") if torch.cuda.is_available() else ("cpu",)):
        for seed in (42, 43, 44):
            for legacy in (True, False):
                print(json.dumps(trial(backend, seed, legacy), allow_nan=False), flush=True)
