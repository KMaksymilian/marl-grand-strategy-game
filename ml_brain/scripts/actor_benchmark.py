"""Pair complete Rust episodes with identical offline Jev responses and different actor concurrency."""

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter, sleep
import tracemalloc

from ml_brain import (
    AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator, NationModelAgent, SettlementModelAgent,
)
from ml_brain.backends.jev import JevBackend
from ml_brain.contracts import DECISION_CONTRACT_VERSION
from ml_brain.episodes.metrics import _percentile


def offline_transport(delay_ms):
    """Choose one tax or construction command per packet and the first legal parameter values."""
    def respond(body, _key, _deadline):
        request = json.loads(body)
        done = json.loads(request["state"])["ordered_commands"]
        answers = {}
        for name, question in request["questions"].items():
            options = question["criteria"]
            if "stop" in options:
                preferred = ("stop",) if done else ("set_tax_rate", "construct", "stop")
                choice = next(key for key in preferred if key in options)
            else:
                choice = next(iter(options))
            answers[name] = {"type": "choice", "choice": choice}
        if delay_ms:
            sleep(delay_ms / 1000)
        return json.dumps({"model": "offline", "answers": answers}).encode()

    return respond


def run(args, workers):
    transport = offline_transport(args.delay_ms)
    with closing(JevBackend(transport=transport, bins=11)) as backend, DualRoleEnvironment(
        args.bridge, args.scenario, command_limit=2, decision_contract_version=DECISION_CONTRACT_VERSION,
    ) as env:
        runner = EpisodeOrchestrator(
            env, AssignmentPolicy(defaults={"nation": "n", "settlement": "s"}),
            nation_agents={"n": NationModelAgent(backend)}, settlement_agents={"s": SettlementModelAgent(backend)},
            policy_seed=args.seed, actor_workers=workers,
        )
        if args.trace:
            tracemalloc.start()
        try:
            start = perf_counter()
            episode = runner.run_episode(args.seed)
            elapsed = perf_counter() - start
            peak = tracemalloc.get_traced_memory()[1] if args.trace else None
        finally:
            if args.trace:
                tracemalloc.stop()
    if not episode.completed or not episode.turns:
        raise RuntimeError(f"incomplete episode: {episode.failure}")
    choices = [c for turn in episode.turns for c in turn.intent.choices]
    errors = Counter(c.status for c in choices if c.status not in ("abstain", "submitted"))
    if errors:
        raise RuntimeError(f"actor failures: {errors}")
    outcomes = Counter(
        action["outcome"]["status"] for turn in episode.turns
        for d in (*turn.result.nation_decisions, *turn.result.settlement_decisions) for action in d.results
    )
    state = episode.final_state
    requests = tuple(t.intent.request_bytes for t in episode.turns)
    actor_ms = [1000 * c.elapsed_s for c in choices]
    turn_ms = [1000 * t.intent.elapsed_s for t in episode.turns]
    row = dict(
        workers=workers, turns=len(requests), turns_per_s=len(requests) / elapsed,
        actor_ms_p50=_percentile(actor_ms, .50), actor_ms_p95=_percentile(actor_ms, .95),
        turn_ms_p50=_percentile(turn_ms, .50), turn_ms_p95=_percentile(turn_ms, .95),
        python_peak_bytes=peak, decisions=len(choices), calls=sum(len(c.calls) for c in choices),
        questions=sum(call.questions for c in choices for call in c.calls),
        applied=outcomes["applied"], rejected=outcomes["rejected"],
        nations=len(state.nation_observations), settlements=len(state.settlement_observations),
        population=sum(s["population"] for s in state.settlement_observations.values()),
        treasury=sum(n["treasury"] for n in state.nation_observations.values()),
        owner_changes=sum(len(t.result.lifecycle["owner_changes"]) for t in episode.turns),
        steps_sha256=sha256(b"".join(requests)).hexdigest(),
    )
    return row, (requests, state, outcomes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=Path)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/ml-brains-evaluation.toml"))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--delay-ms", type=int, default=10)
    parser.add_argument("--trace", action="store_true", help="Trace Python allocations separately from timing runs.")
    args = parser.parse_args()
    if args.delay_ms < 0 or not 2 <= args.workers <= 64:
        parser.error("require nonnegative delay and 2 to 64 workers")
    serial, expected = run(args, 1)
    concurrent, observed = run(args, args.workers)
    if expected != observed:
        raise RuntimeError("step bytes, terminal observations or action counts differ between runs")
    print(json.dumps({"config": vars(args), "serial": serial, "concurrent": concurrent}, default=str))


if __name__ == "__main__":
    main()
