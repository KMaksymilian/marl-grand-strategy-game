"""Train or evaluate one settlement in the joint Rust simulation."""
import argparse
from copy import deepcopy
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from statistics import mean, median

from .benchmark_encoder import category_bytes
from ..algorithms.td_falcon import Config, Scale, TDFalcon
from ..algorithms.td_falcon.checkpoint import read_weights
from ..environment import DualRoleEnvironment
from ..episodes.sequential import Controller, CreditAssignment, Discount, Mode, _start, run_episode
from ..policies.encoding import Encoder, Profile
from ..policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ..policies.discretization import training_domains
from ..policies.td_online import TDFalconLearner


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bridge", default=os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe"))
    p.add_argument("--scenario", default="scenarios/reference-trade.toml")
    p.add_argument("--output", type=Path, default=Path("target/online"))
    p.add_argument("--load", type=Path)
    p.add_argument("--fine-tune", action="store_true",
                   help="import compatible knowledge with fresh exploration (requires --load and train)")
    p.add_argument("--save", type=Path)
    p.add_argument("--profile", choices=["compact", "detailed", "economic_v2"], default="compact")
    p.add_argument("--mode", choices=["train", "eval"], default="train")
    p.add_argument("--diagnostics", choices=["light", "trace"], default="light")
    p.add_argument("--credit-assignment", choices=[c.value for c in CreditAssignment], default="sarsa_lambda")
    p.add_argument("--gamma-environment", "--gamma-turn", dest="gamma_turn", type=float, default=.99)
    p.add_argument("--trace-horizon-turns", type=int, default=10)
    for name, default in (("seed", 7), ("policy-seed", 7), ("actor", 0), ("bins", 16),
                          ("turns", 10), ("command-limit", 3)):
        p.add_argument("--" + name, type=int, default=default)
    for name, default in (("state-vigilance", .999), ("action-vigilance", .999),
                          ("epsilon", None), ("alpha-td", .5), ("scale", 100.),
                          ("lambda-environment", .95), ("lambda-internal", 1.), ("gamma-internal", 1.)):
        p.add_argument("--" + name, type=float, default=default)
    return p.parse_args(argv)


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
                if row.get("credit_assignment") != CreditAssignment.SARSA_LAMBDA:
                    print(json.dumps(row), file=self.stream)
                    raise RuntimeError(f"failed settlement packet {row}")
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
        return dict(allocated_matrix_bytes=memory.rows.nbytes if memory else 0,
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
                      credit_assignment, command_limit, **trace_parameters):
    schema = encoder.schema()
    extra = dict(traces=trace_parameters) if credit_assignment == CreditAssignment.SARSA_LAMBDA else {}
    return dict(version=2, schema=schema["id"], encoder_version=schema["version"],
                role=schema["role"], profile=schema["profile"], domains=schema["domains"],
                reward="settlement-welfare-v1", scale=scale, gamma_turn=gamma_turn,
                gamma_internal=gamma_internal, credit_assignment=credit_assignment,
                command_limit=command_limit, config=asdict(config), **extra)


def fine_tune(model, config):
    """Keep lifetime update statistics with prototypes, restart exploration."""
    if (model.config.state_dim, model.config.action_dim) != (config.state_dim, config.action_dim):
        raise ValueError("incompatible dimensions")
    result = TDFalcon(config)
    result._nodes = deepcopy(model._nodes)
    if result._memory is not None and result._nodes:
        result._memory.write(0, result._nodes)
    result._updates, result._error = model._updates, model._error
    return result


def _metadata(path, contract):
    payload = dict(contract=contract, model_sha256=sha256(path.read_bytes()).hexdigest())
    payload["digest"] = sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return payload


def _restore(path, contract, config, importing):
    if importing:
        source_config, model = read_weights(path)
    else:
        model = TDFalcon.load(path)
        source_config = model.config
    metadata = Path(str(path) + ".meta.json")
    saved = json.loads(metadata.read_text()) if metadata.exists() else None
    if not isinstance(saved, dict) or not isinstance(saved.get("contract"), dict):
        raise ValueError("incompatible legacy or missing metadata, require contract v2")
    old = saved["contract"]
    if saved != _metadata(path, old):
        raise ValueError("incompatible metadata or model digest")
    if isinstance(old.get("config"), dict) and "backend" not in old["config"]:
        old["config"].update(backend="python", device=None)
    if old.get("config") != asdict(source_config):
        raise ValueError("incompatible metadata or model digest")
    allowed = {"config", "credit_assignment", "gamma_internal", "gamma_turn", "traces"} if importing else set()
    changed = sorted(k for k in old.keys() | contract.keys()
                     if k not in allowed and (k not in old or k not in contract or old[k] != contract[k]))
    if "config" in changed:
        changed.extend(k for k, v in asdict(config).items() if old["config"].get(k) != v)
    if changed:
        raise ValueError("incompatible checkpoint fields: " + ", ".join(changed))
    return fine_tune(model, config) if importing else model


def run(args):
    actor = ("settlement", args.actor)
    domains = training_domains(args.profile, args.bins)
    trace = args.diagnostics == "trace"
    args.output.mkdir(parents=True, exist_ok=True)
    with DualRoleEnvironment(args.bridge, args.scenario, command_limit=args.command_limit,
                             economic_context=args.profile == "economic_v2") as env:
        sample = env.reset(args.seed)
        if args.actor not in sample.settlement_observations:
            raise ValueError(f"unknown settlement {args.actor}")
        start = _start(sample, actor, domains)
        if args.profile == "economic_v2":
            from ..policies.encoding.contextual import ContextEncoder
            encoder = ContextEncoder(start, args.profile)
        else:
            encoder = Encoder(start, Profile(args.profile))
        if args.fine_tune and (not args.load or args.mode != "train"):
            raise ValueError("--fine-tune requires --load and --mode train")
        exploration = {} if args.epsilon is None else dict(epsilon_start=args.epsilon, epsilon_end=args.epsilon)
        config = Config(encoder.state_dim, encoder.action_dim, seed=args.policy_seed,
                        state_vigilance=args.state_vigilance, action_vigilance=args.action_vigilance,
                        alpha_td=args.alpha_td, **exploration)
        contract = learning_contract(encoder, config, scale=args.scale, gamma_turn=args.gamma_turn,
                                     gamma_internal=args.gamma_internal, credit_assignment=args.credit_assignment,
                                     command_limit=args.command_limit, **trace_options(args))
        model = _restore(args.load, contract, config, args.fine_tune) if args.load else TDFalcon(config)
        model.mode = args.mode
        initial = model.get_metrics()
        with (args.output / "events.jsonl").open("w", encoding="utf8") as stream:
            log = Diagnostics(stream, model, actor, trace)
            learner = TDFalconLearner(model, encoder, Scale(args.scale), emit=log, trace=trace,
                                      **trace_options(args))

            def resolve(key, period):
                if key == actor and period == 0:
                    return Controller(learner=learner, mode=Mode(args.mode))
                bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
                return Controller(agent=bot())

            report = run_episode(env, seed=args.seed, policy_seed=args.policy_seed, resolve=resolve,
                                 episode_id=args.output.name, max_turns=args.turns, domains=domains,
                                 discount=Discount(args.gamma_internal, args.gamma_turn),
                                 credit_assignment=CreditAssignment(args.credit_assignment),
                                 emit=log, retain_trajectories=False)
            if report.failure:
                raise RuntimeError(report.failure)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        model.save(args.save)
        Path(str(args.save) + ".meta.json").write_text(json.dumps(_metadata(args.save, contract)))
    result = dict(args=vars(args), contract=contract, config=asdict(model.config),
                  turns=report.turns, closure_turns=report.closure_turns, reason=report.reason, initial=initial, final=model.get_metrics(),
                  **log.summary())
    (args.output / "summary.json").write_text(json.dumps(result, default=str, indent=2))
    return result


if __name__ == "__main__":
    result = run(arguments())
    print(json.dumps({k: result[k] for k in ("turns", "closure_turns", "reason", "final", "bytes", "digest")}))
