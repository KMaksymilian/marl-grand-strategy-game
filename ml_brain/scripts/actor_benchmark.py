"""Pair complete Rust episodes with identical offline Jev responses and different actor concurrency."""

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from time import perf_counter, sleep
import tracemalloc

from ml_brain import (
    AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator, NationModelAgent, SettlementModelAgent,
    TurnRequest, serialize_step_request,
)
from ml_brain.backends.jev import JevBackend
from ml_brain.connection.contracts import DECISION_CONTRACT_VERSION, NationDecision, SettlementDecision
from ml_brain.evaluation.metrics import _percentile
from ml_brain.scripts.decision_benchmark import OfflinePlanner, WORKLOADS, actors, stage_two_spaces
from ml_brain.scripts.episode_usage import estimate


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


def stage_two(args, variant, target, workload):
    """Run a full serial episode. Keep the engine limit at five in every arm."""
    counts = {role: Counter(applied=0, rejected=0) for role in ("nation", "settlement")}
    digest = sha256()
    with closing(OfflinePlanner(variant, target, workload)) as backend, DualRoleEnvironment(
        args.bridge, args.scenario, command_limit=5,
    ) as env:
        state = env.reset(args.seed)
        if args.turns > state.turn_limit:
            raise ValueError("requested horizon exceeds the scenario turn limit")
        sizes = [len(obs["territory"]) for obs in state.settlement_observations.values()]
        start = perf_counter()
        for _ in range(args.turns):
            batch = {"nation": [], "settlement": []}
            for obs, ctx in actors(state):
                row = counts[ctx.role]
                # Bound tracing overhead by sampling the first actor per role.
                trace = not row["decisions"] or args.trace
                if trace:
                    tracemalloc.start()
                try:
                    actions = backend.decision(obs, ctx, row)
                    if trace:
                        row["peak_bytes"] = max(row["peak_bytes"], tracemalloc.get_traced_memory()[1])
                finally:
                    if trace:
                        tracemalloc.stop()
                if actions:
                    decision = NationDecision if ctx.role == "nation" else SettlementDecision
                    batch[ctx.role].append(decision(ctx.entity_id, actions))
            request = TurnRequest(state.turn, batch["nation"], batch["settlement"])
            digest.update(serialize_step_request(request))
            response = env.step(request)
            for role, row in counts.items():
                for decision in getattr(response, role + "_decisions"):
                    for item in decision.results:
                        row[item["outcome"]["status"]] += 1
            state = response.state
        elapsed = perf_counter() - start
        settings = backend.identity().settings
    for row in counts.values():
        if row["commands"] != row["applied"] + row["rejected"]:
            raise RuntimeError("submitted actions and outcomes disagree")
        row["requests_per_command"] = row["requests"] / row["commands"] if row["commands"] else None
        row["automatic_fraction"] = row["automatic"] / row["stages"] if row["stages"] else None
        row.update(estimate(row, args.input_rate, args.output_rate))
    return dict(variant=variant, settings=settings, seed=args.seed, scenario=str(args.scenario),
                turns=state.turn, target=target, workload=workload, limit=5, elapsed_s=elapsed,
                territory_sizes=sizes, steps_sha256=digest.hexdigest(), roles=counts,
                peak_sample="all decisions" if args.trace else "first decision per role",
                estimate_method="JSON body and scripted response bytes / 4, illustrative USD per million",
                input_rate=args.input_rate, output_rate=args.output_rate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=Path)
    parser.add_argument("--scenario", type=Path)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--delay-ms", type=int, default=10)
    parser.add_argument("--trace", action="store_true", help="Trace Python allocations separately from timing runs.")
    parser.add_argument("--stage-2", action="store_true", help="Measure serial offline Stage II episodes.")
    parser.add_argument("--variants", nargs="+", choices=stage_two_spaces(), default=["A", "I"])
    parser.add_argument("--workload", nargs="+", choices=WORKLOADS, default=["mixed"])
    parser.add_argument("--turns", type=int, default=100)
    parser.add_argument("--packets", nargs="+", type=int, choices=(1, 3, 5), default=[1, 3, 5])
    parser.add_argument("--input-rate", type=float, default=1, help="Hypothetical USD per million input tokens.")
    parser.add_argument("--output-rate", type=float, default=5, help="Hypothetical USD per million output tokens.")
    args = parser.parse_args()
    if args.stage_2:
        args.scenario = args.scenario or Path("scenarios/continental-training.toml")
        if args.turns < 1 or any(not isfinite(x) or x < 0 for x in (args.input_rate, args.output_rate)):
            parser.error("require positive turns and finite nonnegative rates")
        for workload in args.workload:
            for target in args.packets:
                for variant in args.variants:
                    print(json.dumps(stage_two(args, variant, target, workload)), flush=True)
        return
    args.scenario = args.scenario or Path("scenarios/ml-brains-evaluation.toml")
    if args.delay_ms < 0 or not 2 <= args.workers <= 64:
        parser.error("require nonnegative delay and 2 to 64 workers")
    serial, expected = run(args, 1)
    concurrent, observed = run(args, args.workers)
    if expected != observed:
        raise RuntimeError("step bytes, terminal observations or action counts differ between runs")
    print(json.dumps({"config": vars(args), "serial": serial, "concurrent": concurrent}, default=str))


if __name__ == "__main__":
    main()
