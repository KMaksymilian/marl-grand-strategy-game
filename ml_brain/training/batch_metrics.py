"""Single controlled settlement, one episode of streaming diagnostics."""
from collections import Counter
import json
from math import fsum, isclose

from ml_brain.training.rewards import SettlementReward, _utilities
from ml_brain.training.diagnostics import Diagnostics


def economy(obs):
    if obs is None:
        return None
    last = obs.get("last_turn") or {}
    return {k: obs.get(k) for k in ("population", "happiness", "gold", "workforce")} | {
        k: last.get(k) for k in ("missing_needs", "produced", "population_consumed", "lost")
    }


def welfare(obs):
    if obs is None:
        return 0.
    scores = _utilities(obs)
    if len(scores) == len(SettlementReward.weights):
        return fsum(scores[key] * weight for key, weight in SettlementReward.weights)


class BatchMetrics(Diagnostics):
    def __init__(self, stream, model, actor, trace, gamma_turn):
        super().__init__(stream, model, actor, trace)
        self.initial = self.previous
        self.gamma = gamma_turn
        self.components = Counter()
        self.collisions = Counter()
        self.legal_duplicates = Counter()
        self.first = self.last = self.start = self.end = None
        self.closed = False

    def reward(self, context):
        feedback = SettlementReward()(context)
        if not self.closed and (context.role, context.actor_id) == self.actor:
            if self.first is None:
                self.first = economy(context.before)
                self.start = welfare(context.before)
            self.last = economy(context.after)
            self.end = welfare(context.after)
            self.closed = context.terminated or context.owner_changed
        return feedback

    def __call__(self, row):
        event = row["event"]
        if event == "actor_turn":
            if (row["role"], row["actor_id"]) != self.actor or row["period"]:
                if self.trace:
                    print(json.dumps(row, allow_nan=False), file=self.stream)
                return
            empty = not row["commands"]
            self.counts["empty"] += empty
            self.counts["stop_first" if empty else "stop_after"] += row["stops"]
            parts = row["components"]
            self.counts["missing"] += any(k.endswith("unavailable") for k in parts)
            self.components.update({k: v for k, v in parts.items() if k.endswith(".reward")})
        if self.trace and event == "decision":
            key = row["parameter"] or "command"
            options = [json.dumps(v, sort_keys=True) for v in row["options"]]
            self.collisions[key] += row["duplicates"]
            self.legal_duplicates[key] += len(options) - len(set(options))
        if self.trace and event in ("decision", "actor_turn", "update", "bootstrap"):
            logical = {k: v for k, v in row.items() if not k.endswith("_ns")}
            if event == "actor_turn":
                # Preserve the existing single-settlement replay digest. These
                # lifecycle flags are already covered by its transition events.
                for key in ("owner_changed", "terminated", "truncated"):
                    logical.pop(key, None)
            self.digest.update(json.dumps(logical, sort_keys=True).encode())
        super().__call__(row)

    def summary(self):
        result = super().summary()
        result.pop("activity")
        final = self.model.get_metrics()
        changes = {k: final[k] - self.initial[k] for k in ("choices", "updates", "categories", "explored")}
        reused = changes["updates"] - changes["categories"]
        turns = max(1, self.counts["actor_turn"])
        rewards = self.series["reward"]
        delta = None if self.start is None or self.end is None else self.end - self.start
        hist = []
        if self.trace:
            hist = [0] * 20
            for node in self.model._nodes:
                hist[min(19, int(node.value[0] * 20))] += 1
        return dict(**result, initial=self.initial, final=final, changes=changes,
                    reused=reused, reuse=reused / max(1, changes["updates"]),
                    exploration_share=changes["explored"] / max(1, changes["choices"]),
                    economy_start=self.first, economy_end=self.last,
                    welfare_start=self.start, welfare_end=self.end, welfare_delta=delta,
                    telescopes=None if self.counts["missing"] or delta is None else
                    isclose(delta, fsum(rewards), abs_tol=1e-12),
                    components=self.components, mean_reward=fsum(rewards) / turns,
                    discounted_return=fsum(r * self.gamma**i for i, r in enumerate(rewards)),
                    empty_share=self.counts["empty"] / turns, collisions=+self.collisions,
                    legal_duplicates=+self.legal_duplicates, q_histogram=hist)
