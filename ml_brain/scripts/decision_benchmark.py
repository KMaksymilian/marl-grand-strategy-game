"""Offline, paired Jev request replay. No provider credentials or network needed."""

import argparse
import json
import os
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
from math import ceil
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from .. import DecisionContext, DualRoleEnvironment, TurnRequest
from ..backends.jev import JevBackend
from ..contracts import _decode_state
from ..environment import _result_or_rejection
from ..policies.observations import compact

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


def capture(directory, bridge):
    directory.mkdir(parents=True, exist_ok=True)
    for name, turns in SCENARIOS.items():
        with Recorder(bridge, f"scenarios/{name}.toml", command_limit=4) as env:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--capture", metavar="BRIDGE")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    if args.capture:
        capture(args.directory, args.capture)
    states = [_decode_state(json.loads((args.directory / f"{name}-{turn}.json").read_bytes()))
              for name, turns in SCENARIOS.items() for turn in turns]
    for label, settings in VARIANTS.items():
        print(json.dumps(dict(variant=label, **measure(states, settings, args.repeats))), flush=True)


if __name__ == "__main__":
    main()
