"""Compare passive bridge response latency and verify the additive wire change."""

import argparse
import csv
import json
import statistics
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path


def exchange(process, request):
    payload = json.dumps(request, separators=(",", ":")).encode() + b"\n"
    start = time.perf_counter_ns()
    process.stdin.write(payload)
    process.stdin.flush()
    raw = process.stdout.readline()
    microseconds = (time.perf_counter_ns() - start) / 1000
    result = json.loads(raw)
    if not result["ok"]:
        raise RuntimeError(result["error"])
    return result["result"], microseconds, len(raw)


def remove_commutes(state):
    removed = 0
    for observation in state["settlement_observations"].values():
        for tile in observation["territory"]:
            if "commute_multiplier" in tile:
                del tile["commute_multiplier"]
                removed += 1
    return removed


def compare(paths, scenario, seed, turns):
    elapsed = [[], []]
    sizes = [[], []]
    with ExitStack() as stack:
        processes = [
            stack.enter_context(subprocess.Popen(
                [path, scenario], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            ))
            for path in paths
        ]
        try:
            legacy, current = [
                exchange(process, {"op": "reset", "seed": seed})[0]
                for process in processes
            ]
            if remove_commutes(legacy) or not remove_commutes(current):
                raise ValueError(f"expected commute fields only in the new bridge for seed {seed}")
            if legacy != current:
                raise ValueError(f"different reset response for seed {seed}")
            for turn in range(turns):
                request = {"op": "step", "request": {
                    "turn": turn, "nation_decisions": [], "settlement_decisions": [],
                }}
                replies = [None, None]
                for index in (turn % 2, 1 - turn % 2):
                    reply, microseconds, size = exchange(processes[index], request)
                    replies[index] = reply
                    elapsed[index].append(microseconds)
                    sizes[index].append(size)
                remove_commutes(replies[1]["state"])
                if replies[0] != replies[1]:
                    raise ValueError(f"different step response for seed {seed}, turn {turn + 1}")
        finally:
            for process in processes:
                process.stdin.close()
    p50 = [round(statistics.median(series), 1) for series in elapsed]
    p95 = [round(statistics.quantiles(series, n=20)[18], 1) for series in elapsed]
    median_bytes = [statistics.median(series) for series in sizes]
    return [seed, *p50, *p95, *median_bytes, turns + 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/game-balancing/generated.toml"))
    parser.add_argument("--seeds", type=int, nargs="+", default=[1504, 1511, 1592])
    parser.add_argument("--turns", type=int, default=500)
    args = parser.parse_args()
    if args.turns < 2:
        parser.error("--turns must be at least 2")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow([
        "seed", "old_step_p50_us", "new_step_p50_us", "old_step_p95_us", "new_step_p95_us",
        "old_step_p50_bytes", "new_step_p50_bytes", "equal_replies_without_commute",
    ])
    for seed in args.seeds:
        writer.writerow(compare((args.old.resolve(), args.new.resolve()), args.scenario, seed, args.turns))


if __name__ == "__main__":
    main()
