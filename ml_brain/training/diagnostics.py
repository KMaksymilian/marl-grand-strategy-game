"""Diagnostics and checkpoint contract for settlement training."""
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil
from statistics import mean, median
import sys

from ..algorithms.td_falcon import TDFalcon


def category_bytes(nodes):
    # Reachable CPython objects, counting shared references only once.
    seen = set()

    def size(obj):
        if id(obj) in seen:
            return 0
        seen.add(id(obj))
        children = obj if isinstance(obj, (tuple, list)) else ()
        if isinstance(obj, dict):
            children = obj.values()
        elif hasattr(obj, "__dict__"):
            children = (vars(obj),)
        return sys.getsizeof(obj) + sum(map(size, children))

    return size(nodes)


def stats(values):
    ordered = sorted(values)
    if ordered:
        return dict(n=len(ordered), mean=mean(ordered), median=median(ordered),
                    p95=ordered[ceil(.95 * len(ordered)) - 1])


class Diagnostics:
    def __init__(self, stream, model, actor, trace):
        self.stream, self.model, self.actor, self.trace = stream, model, actor, trace
        self.series = defaultdict(list)
        self.counts = Counter()
        self.commands = Counter()
        self.activity = Counter()
        self.digest = sha256()
        self.previous = model.get_metrics()
        self._selection_offset = 0

    def selection_finished(self, duration):
        self.series["select_ns"].append(duration)

    def __call__(self, row):
        event = row["event"]
        if event == "actor_turn":
            if (row["role"], row["actor_id"]) != self.actor or row["period"] != 0:
                return
            self.counts["timeouts"] += row.get("status") == "timeout"
            if row["fallbacks"]:
                if not self.trace:
                    print(json.dumps(row), file=self.stream)
            self.commands.update(a["type"] for a in row["actions"])
            for key in ("commands", "decisions", "forced", "stops", "fallbacks", "invalid", "voluntary"):
                self.counts[key] += row[key]
        elif event == "decision":
            if self.trace:
                self.counts["duplicates"] += row["duplicates"]
            if "category" in row:
                self.counts["recognized"] += row["recognized"]
                self.counts["miss" if row["category"] is None else "hit"] += 1
        elif self.trace and event == "update" and "category" in row:
            self.activity[row["category"]] += 1
        elif event == "turn":
            current = dict(updates=self.model._updates, categories=len(self.model._nodes))
            delta = current["updates"] - self.previous["updates"]
            created = current["categories"] - self.previous["categories"]
            row = dict(row, before=self.previous["categories"], new=created, reused=delta-created,
                       categories=current["categories"], updates=current["updates"])
            if self.trace:
                row["bytes"] = category_bytes(self.model._nodes)
                row["selections_ns"] = self.series["select_ns"][self._selection_offset:]
                self._selection_offset = len(self.series["select_ns"])
            self.previous = current
        self.counts[event] += 1
        if event == "update" and "active_trace_count" in row:
            self.counts["historical_updates"] += row["historical_updates"]
            self.counts["trace_updates"] += row["active_trace_count"]
            self.counts["created_categories"] += int(row["created"])
        if event == "actor_turn":
            for key in ("raw_counts", "policy_counts"):
                self.series[key].extend(row[key])
        for key, value in row.items():
            if type(value) in (float, int) and (key.endswith("_ns") or key in (
                    "reward", "commands", "q_before", "q_after", "abs_td", "change",
                    "state_match", "action_match", "target", "bootstrap", "encoded_target",
                    "reward_raw", "q_current", "q_next_selected", "td_error_raw", "td_error_encoded",
                    "active_trace_count", "elapsed_environment_turns", "effective_horizon_turns")):
                self.series[key].append(value)
        if event in ("decision", "actor_turn", "update"):
            keys = ("turn", "index", "actions", "results", "reward", "target", "categories", "q_after")
            if event == "decision":
                keys = ("index", "categories")
            self.digest.update(json.dumps([row.get(k) for k in keys], sort_keys=True).encode())
        if self.trace or event in ("turn", "overflow"):
            print(json.dumps(row, allow_nan=False), file=self.stream)

    def summary(self):
        nodes = self.model._nodes
        q = [node.value[0] for node in nodes] if self.trace else []
        config = self.model.config
        # Active float64 payload, excluding allocator and object overhead.
        size = (category_bytes(nodes) if self.trace else
                len(nodes) * 16 * (config.state_dim + config.action_dim + 1))
        memory = self.model._memory
        return dict(allocated_matrix_bytes=memory.rows.nbytes,
                    trace_updates_per_decision=self.counts["trace_updates"]/max(1, self.counts["voluntary"]),
                    total_reward=sum(self.series["reward"]), counts=self.counts, commands=self.commands, activity=self.activity,
                    bytes=size, bytes_per_category=size/len(nodes) if nodes else None,
                    q=stats(q), headroom=stats(1-x for x in q), digest=self.digest.hexdigest(),
                    stats={k: stats(v) for k, v in self.series.items()})


def trace_options(options):
    return dict(lambda_environment=options.lambda_environment,
                lambda_internal=options.lambda_internal,
                trace_horizon_turns=options.trace_horizon_turns)


def learning_contract(encoder, config, *, scale, gamma_turn, gamma_internal,
                      command_limit, **trace_parameters):
    schema = encoder.schema()
    return dict(version=3, schema=schema["id"], encoder_version=schema["version"],
                role=schema["role"], profile=schema["profile"], domains=schema["domains"],
                reward="settlement-welfare-v1", scale=scale, gamma_turn=gamma_turn,
                gamma_internal=gamma_internal, credit_assignment="sarsa_lambda",
                command_limit=command_limit, config=asdict(config), traces=trace_parameters)


def fine_tune(model, config):
    """Keep lifetime update statistics with prototypes, restart exploration."""
    if (model.config.state_dim, model.config.action_dim) != (config.state_dim, config.action_dim):
        raise ValueError("incompatible dimensions")
    result = TDFalcon(config)
    if config.max_categories is not None and len(model._nodes) > config.max_categories:
        raise ValueError("source exceeds category limit")
    result._capacity_rejections = model._capacity_rejections
    result._nodes = deepcopy(model._nodes)
    if result._nodes:
        result._memory.write(0, result._nodes)
    result._updates, result._error = model._updates, model._error
    return result
