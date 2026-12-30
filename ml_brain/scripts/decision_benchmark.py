"""Offline, paired Jev request replay. No provider credentials or network needed."""

import argparse
import json
import os
import re
from collections import Counter
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
from math import ceil
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from .. import DecisionContext, DualRoleEnvironment, TurnRequest
from ..backends.jev import JevBackend
from ml_brain.connection.contracts import _decode_state
from ml_brain.connection.environment import _result_or_rejection
from ml_brain.encoding.observations import compact
from ..policies.space import PolicySpace

SCENARIOS = {"ml-brains-evaluation": (0, 3), "continental-training": (0, 25, 75)}
BASE = dict(compact=False, cache_catalog=False, strategy="sequential", keep_alive=False)
COMBINED = dict(compact=True, cache_catalog=True, strategy="adaptive", keep_alive=True, bins=9)
VARIANTS = {
    "A": BASE,
    "B": dict(BASE, compact=True),
    "C": dict(BASE, compact=True, cache_catalog=True),
    "D": dict(BASE, bins=9),
    "E": dict(BASE, strategy="batch"),
    "F": dict(BASE, strategy="adaptive"),
    "G": dict(BASE, keep_alive=True),
    # H compares schedulers over complete games in actor_benchmark.
    "I": COMBINED,
    "I-exact": dict(COMBINED, bins=None),
    "I-sequential": dict(COMBINED, strategy="sequential"),
    "I-full": dict(COMBINED, compact=False),
    "I-cold": dict(COMBINED, cache_catalog=False),
    "I-close": dict(COMBINED, keep_alive=False),
}


class Recorder(DualRoleEnvironment):
    def _exchange(self, payload):
        self.raw = super()._exchange(payload)
        return self.raw


def capture(directory, bridge, command_limit=4):
    directory.mkdir(parents=True, exist_ok=True)
    for name, turns in SCENARIOS.items():
        with Recorder(bridge, f"scenarios/{name}.toml", command_limit=command_limit) as env:
            state = env.reset(2026)
            while True:
                if state.turn in turns:
                    result = _result_or_rejection(env.raw, state.turn)
                    path = directory / f"{name}-{state.turn}.json"
                    path.write_text(compact(result.get("state", result)), encoding="utf-8")
                if state.turn == turns[-1]:
                    break
                state = env.step(TurnRequest(state.turn, (), ())).state


def scripted(body):
    request = json.loads(body)
    state = json.loads(request["state"])
    answers = {}
    for key, question in request["questions"].items():
        options = question["criteria"]
        choice = next(iter(options))
        if "stop" in options:
            choice = "stop"
            if not state["ordered_commands"]:
                choice = next((k for k in ("construct", "set_tax_rate") if k in options), "stop")
        answers[key] = {"type": "choice", "choice": choice}
    return compact({"answers": answers}).encode()


class LocalSocket:
    """Feed the standard-library HTTP parser, counting simulated connection setup."""

    def settimeout(self, value):
        pass

    def close(self):
        pass

    def sendall(self, data):
        if not data.startswith(b"POST "):
            self.body = data

    def makefile(self, mode):
        data = scripted(self.body)
        return BytesIO(f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)


def actors(state):
    for role, observations, types, candidates in (
        ("nation", state.nation_observations, state.nation_action_types, state.decision_contract.nations),
        ("settlement", state.settlement_observations, state.settlement_action_types, state.decision_contract.settlements),
    ):
        for actor, obs in observations.items():
            yield obs, DecisionContext(state.turn, actor, role, types, 17, monotonic() + 10,
                                       state.decision_contract.command_limit, candidates[actor], 3)


def measure(states, settings, repeats):
    connections = 0

    class LocalConnection(HTTPConnection):
        def connect(self):
            nonlocal connections
            connections += 1
            self.sock = LocalSocket()

    elapsed, calls, hits = [], [], 0
    digest = sha256()
    with patch.dict(os.environ, TYPESAFE_API_KEY="offline-benchmark"), patch(
        "ml_brain.backends.jev_transport.HTTPSConnection", LocalConnection
    ), closing(JevBackend(**settings)) as backend:
        for _ in range(repeats):
            for state in states:
                for obs, ctx in actors(state):
                    replies = []
                    choice = backend.decide_candidates(obs, ctx, on_reply=replies.append)
                    digest.update(compact(choice).encode())
                    reply = replies[-1]
                    elapsed.append(reply.elapsed_s * 1000)
                    calls.extend(reply.calls)
                    hits += int(bool(reply.catalog_hit))
    elapsed.sort()
    return dict(decisions=len(elapsed), calls=len(calls), questions=sum(c.questions for c in calls),
                connections=connections, hits=hits, state_bytes=sum(c.context_bytes for c in calls),
                body_bytes=sum(c.request_bytes for c in calls), tokens=None,
                p50_ms=round(elapsed[ceil(len(elapsed)*.5)-1], 3),
                p95_ms=round(elapsed[ceil(len(elapsed)*.95)-1], 3), digest=digest.hexdigest()[:16])


def stage_two_spaces():
    """Cumulative A–F, separate compression and ranking arms, combined I."""
    b = PolicySpace(prices=False, single_offer=False, trade_pairs=False,
                    storage=False, compress=False, top_k=None)
    c = replace(b, prices=True)
    d = replace(c, single_offer=True)
    e = replace(d, trade_pairs=True)
    f = replace(e, storage=True)
    return dict(A=None, B=b, C=c, D=d, E=e, F=f, G=replace(f, compress=True),
                H=replace(f, top_k=8), I=PolicySpace())


_SETTLEMENT = ("construct", "set_building_workers", "publish_market_offers",
               "order_caravan", "set_storage_order")
_NATION = ("set_tax_rate", "subsidize")
WORKLOADS = {
    "mixed": (_SETTLEMENT, _NATION),
    "construction": (("construct",), _NATION),
    "workers": (("set_building_workers",), _NATION),
    "trade": (("publish_market_offers", "order_caravan"), _NATION),
    "storage": (("set_storage_order",), _NATION),
    "tax": (_SETTLEMENT, ("set_tax_rate",)),
    "subsidies": (_SETTLEMENT, ("subsidize",)),
}


def _script_choice(state, question, target, workload):
    options = question["criteria"]
    if "stop" in options:
        done = len(state["ordered_commands"])
        if done >= target:
            return "stop"
        settlement = state["role"] == "settlement"
        rotation = WORKLOADS[workload][0 if settlement else 1]
        index = (state["actor_id"] + state["turn"] + done) % len(rotation)
        # A new settlement has no buildings. Bootstrap staffing via construction.
        fallback = ("construct", "set_building_workers", "clear_market_offers") if settlement else _NATION
        preferred = rotation[index:] + rotation[:index] + fallback + ("stop",)
        return next(key for key in preferred if key in options)

    selected = dict(state.get("selected_parameters", ()))
    if workload == "workers":
        # The alphabetical first blueprint (bakery) needs refined materials
        # absent from continental-training. Start with a wood-funded project.
        for kind in ("plantation", "logging_camp", "ranch"):
            for key, value in options.items():
                if value == f'"{kind}"' or value.startswith(f"building_type={kind},"):
                    return key
        if selected.get("type") == "set_building_workers":
            for key, value in options.items():
                if value in ("20", "20 workers") or value.endswith("workers=20"):
                    return key
    if '"add"' in options.values():
        # Match the single-item policy on the unrestricted V3 control.
        want = '"done"' if "resource" in selected else '"add"'
        return next((key for key, value in options.items() if value == want), next(iter(options)))
    if "rate_bits" in question["instructions"]:
        # Prefer 20% including in hierarchical binary32 groups. A zero-tax
        # script would prevent the treasury from funding later subsidies.
        def distance(key):
            rates = [float(v) for v in re.findall(r"([-+.\deE]+) tax fraction", options[key])]
            if not rates:
                return float("inf")
            return max(min(rates) - .2, .2 - max(rates), 0)
        return min(options, key=distance)
    if "price_per_unit" in question["instructions"] and "1" in options.values():
        return next(key for key, value in options.items() if value == "1")
    return next(iter(options))


class OfflinePlanner(JevBackend):
    """Exercise production planning and serialization without starting I/O threads."""

    def __init__(self, variant, target, workload):
        self.target = target
        self.workload = workload
        self.counts = Counter()
        super().__init__(transport=self.respond, space=stage_two_spaces()[variant], on_stage=self.stage)

    def stage(self, stage):
        size = len(stage.options)
        if not size:
            raise RuntimeError(f"empty policy domain for {stage.parameter}")
        self.counts["stages"] += 1
        self.counts["automatic"] += size == 1
        self.counts["candidates"] += size
        if stage.parameter == "site":
            self.counts["max_sites"] = max(size, self.counts["max_sites"])

    def _send(self, body, deadline, dispatch):
        dispatch(0)
        return self.respond(body, None, deadline), None

    def respond(self, body, _key, _deadline):
        request = json.loads(body)
        state = json.loads(request["state"])
        result = compact({"answers": {
            key: dict(type="choice", choice=_script_choice(state, question, self.target, self.workload))
            for key, question in request["questions"].items()
        }}).encode()
        self.counts["response_bytes"] += len(result)
        return result

    def decision(self, obs, ctx, counts):
        self.counts = counts
        replies = []
        choice = self.decide_candidates(obs, ctx, on_reply=replies.append)
        reply = replies[-1]
        actions = choice.get("actions", ())
        counts["decisions"] += 1
        counts["commands"] += len(actions)
        counts["target_met"] += len(actions) == self.target
        counts["requests"] += len(reply.calls)
        counts["observation_bytes"] += len(compact(obs).encode())
        counts["preparation_s"] += reply.elapsed_s - sum(c.transport_s for c in reply.calls)
        for action in actions:
            counts["command_" + action["type"]] += 1
        for call in reply.calls:
            for field in ("questions", "context_bytes", "request_bytes"):
                counts[field] += getattr(call, field)
        return actions


def paired_snapshots(states, variant, target, workload, repeats):
    """Keep opening states identical across variants, without applying proposals."""
    counts = {role: Counter() for role in ("nation", "settlement")}
    digest = sha256()
    with closing(OfflinePlanner(variant, target, workload)) as backend:
        for _ in range(repeats):
            for state in states:
                if state.decision_contract.command_limit != 5:
                    raise ValueError("use --capture with --stage-2 in a separate directory for limit five")
                for obs, ctx in actors(state):
                    actions = backend.decision(obs, ctx, counts[ctx.role])
                    digest.update(compact(actions).encode())
        return dict(variant=variant, settings=backend.identity().settings, workload=workload,
                    target=target, roles=counts, repeats=repeats, proposals_sha256=digest.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?",
                        help="Snapshot directory (default: .local/experiments/agent-infrastructure/<phase>/states).")
    parser.add_argument("--capture", metavar="BRIDGE")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--stage-2", action="store_true", help="Use a separate capture directory for V3 limit five.")
    parser.add_argument("--packets", nargs="+", type=int, choices=(1, 3, 5), default=[1, 3, 5])
    parser.add_argument("--workload", choices=WORKLOADS, default="mixed")
    args = parser.parse_args()
    if args.directory is None:
        phase = "stage-2" if args.stage_2 else "pilot"
        args.directory = Path(".local/experiments/agent-infrastructure") / phase / "states"
    if args.repeats < 1:
        parser.error("repeats must be positive")
    if args.capture:
        capture(args.directory, args.capture, 5 if args.stage_2 else 4)
    states = [_decode_state(json.loads((args.directory / f"{name}-{turn}.json").read_bytes()))
              for name, turns in SCENARIOS.items() for turn in turns]
    if args.stage_2:
        for target in args.packets:
            for variant in stage_two_spaces():
                row = paired_snapshots(states, variant, target, args.workload, args.repeats)
                print(json.dumps(row), flush=True)
        return
    for label, settings in VARIANTS.items():
        print(json.dumps(dict(variant=label, **measure(states, settings, args.repeats))), flush=True)


if __name__ == "__main__":
    main()
