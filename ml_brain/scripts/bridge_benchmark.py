"""Free, deterministic bridge and representation probes. Run from the repository root.

    python -m ml_brain.scripts.bridge_benchmark --repeat 7

Timings in microseconds are medians, not additive. State probes use the bridge
reply re-encoded in Python. They are not measurements of Rust serialization.
No-op steps include Rust, pipes, the I/O thread and Python validation.
"""

import argparse
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from ml_brain.connection.contracts import DecisionContext, TurnRequest, _decode_state
from ml_brain.connection.environment import DualRoleEnvironment, _load_json, _result_or_rejection, serialize_step_request
from ml_brain.evaluation.journal import EpisodeJournal
from ml_brain.connection.orchestrator import TurnIntent
from ..policies.candidates import CandidatePacket
from ml_brain.encoding.language_models.codec import DecisionCodec
from ml_brain.encoding.rl.numeric import Encoder
from ml_brain.encoding.observations import CatalogCache, compact, overview


class _Probe(DualRoleEnvironment):
    def _exchange(self, payload):
        self.reply = super()._exchange(payload)
        return self.reply


def _time(fn):
    start = perf_counter_ns()
    result = fn()
    return (perf_counter_ns() - start) / 1000, result


def _sizes(obs, dynamic, encoded):
    # Compare three encodings of the SAME visible territory, preserving site order.
    tiles = obs["territory"]
    columns = sorted({key for tile in tiles for key in tile})
    rows = [[tile.get(key) for key in columns] for tile in tiles]
    tsv = "\n".join(["\t".join(columns), *("\t".join(map(compact, row)) for row in rows)])
    brief = "\n".join(f"{key}={compact(value)}" for key, value in overview(dynamic).items())
    return {
        "full": len(compact(obs)), "building_types": len(compact(obs["building_types"])),
        "dynamic": len(compact(dynamic)), "overview": len(compact(overview(dynamic))),
        "overview_text": len(brief), "numeric_json": len(compact(asdict(encoded))),
        "tiles_json": len(compact(tiles)), "tiles_columns_rows": len(compact([columns, rows])),
        "tiles_tsv": len(tsv),
    }


def _snapshot(env, state, repeat):
    data = _result_or_rejection(env.reply, state.turn)
    raw = data.get("state", data)
    blob = compact(raw).encode()
    contract = state.decision_contract
    actor = min(state.settlement_observations)
    obs = state.settlement_observations[actor]
    context = DecisionContext(
        state.turn, actor, "settlement", state.settlement_action_types, 0, float("inf"),
        contract.command_limit, contract.settlements[actor], contract.version,
    )
    cache = CatalogCache()
    _, dynamic = cache.split(obs)
    encoder = Encoder()
    encoded = encoder.encode(obs)
    codec = DecisionCodec()
    request = TurnRequest(state.turn, (), ())
    tasks = {
        "state_encode": lambda: compact(raw).encode(),
        "state_load": lambda: _load_json(blob),
        "state_validate": lambda: _decode_state(raw),
        "request_encode": lambda: serialize_step_request(request),
        "actor_copy": lambda: deepcopy(obs),
        "actor_packet_first_stage": lambda: CandidatePacket(obs, context).stage,
        "actor_text_prompt": lambda: codec.build_prompt(obs, context),
        "catalog_cold": lambda: CatalogCache().split(obs),
        "catalog_hit": lambda: cache.split(obs),
        "actor_numeric_cold": lambda: Encoder().encode(obs),
        "actor_numeric_hit": lambda: encoder.encode(obs),
    }
    samples = {key: [] for key in tasks}
    for _ in range(repeat):
        for key, fn in tasks.items():
            samples[key].append(_time(fn)[0])
    return {
        "turn": state.turn, "settlements": len(state.settlement_observations),
        "state_sha256": sha256(blob).hexdigest(), "state_bytes": len(blob),
        "candidate_bytes": len(compact(raw["decision_contract"]).encode()),
        "catalog_bytes_all": sum(len(compact(o["building_types"]).encode())
                                 for o in state.settlement_observations.values()),
        "actor": actor, "chars": _sizes(obs, dynamic, encoded),
        "median_us": {key: round(median(values), 2) for key, values in samples.items()},
    }


def benchmark(binary, scenario, turns, repeat):
    steps, intents, results, snapshots = [], [], [], []
    with TemporaryDirectory() as directory, _Probe(binary, scenario, command_limit=4) as env:
        state = env.reset()
        journal = EpisodeJournal(
            Path(directory) / "probe", binary_path=binary, scenario_path=scenario, revision="probe",
        )
        journal.start(state)
        while True:
            if state.turn in turns:
                snapshots.append(_snapshot(env, state, repeat))
            if state.turn == max(turns):
                break
            request = TurnRequest(state.turn, (), ())
            intent = TurnIntent(state, (), (), request, serialize_step_request(request))
            if state.turn < repeat:
                intents.append(_time(lambda: journal.append_intent(intent))[0])
            elapsed, result = _time(lambda: env.step(request))
            steps.append(elapsed)
            if state.turn < repeat:
                results.append(_time(lambda: journal.append_result(result))[0])
            state = result.state
    return {
        "scenario": scenario.name, "binary": str(binary), "repeat": repeat, "steps": len(steps),
        "journal_samples": len(results), "median_step_us": round(median(steps), 2),
        "median_journal_intent_us": round(median(intents), 2),
        "median_journal_result_us": round(median(results), 2),
        "snapshots": snapshots,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/debug/simulation_bridge"))
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    binary = args.binary
    if not binary.exists() and binary.with_suffix(".exe").exists():
        binary = binary.with_suffix(".exe")
    for name, turns in (("ml-brains-evaluation", (0, 3, 5)), ("continental-training", (0, 25, 75))):
        print(compact(benchmark(binary, Path("scenarios") / f"{name}.toml", turns, args.repeat)))


if __name__ == "__main__":
    main()
