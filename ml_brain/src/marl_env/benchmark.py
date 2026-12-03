"""Time the persistent bridge with one representative action per agent per turn."""

import argparse
import json
import statistics
import tempfile
import tomllib
from pathlib import Path
from time import perf_counter

from .environment import SettlementEnvironment


def _write_larger_scenario(directory: Path, rules: Path, agents: int, turns: int) -> Path:
    path = directory / "synthetic-trade.toml"
    provinces = [[province] * 6 for province in range(agents) for _ in range(2)]
    source = [
        "seed = 2026",
        f"turn_limit = {turns}",
        f"rules_directory = {json.dumps(rules.as_posix(), ensure_ascii=False)}",
        "[map]",
        'kind = "authored"',
        f"province_rows = {json.dumps(provinces)}",
        "elevation = 0.5",
        "moisture = 0.45",
    ]
    for province in range(agents):
        source.extend([
            "[[settlements]]",
            f"province = {province}",
            f"capital = {{ x = 0, y = {2 * province} }}",
            "[settlements.start]",
            "population = 100",
            "warehouse_capacity_display_units = 500",
            "materials_display_units = { wood = 100, grain = 100, bread = 20, beer = 10 }",
        ])
    path.write_text("\n".join(source) + "\n", encoding="utf-8")
    return path


def _measure(binary: Path, scenario: Path, warmup: int, turns: int) -> dict:
    with SettlementEnvironment(binary, scenario) as env:
        env.reset()
        actions = {agent_id: [{"type": "clear_market_offers"}] for agent_id in env.agent_ids}
        for _ in range(warmup):
            env.step(actions)
        sizes = []
        start = perf_counter()
        for _ in range(turns):
            result = env.step(actions)
            sizes.append((result.request_bytes, result.response_bytes))
        elapsed = perf_counter() - start
        requests, responses = zip(*sizes)
        return {
            "settlements": len(env.agent_ids),
            "turns": turns,
            "seconds": round(elapsed, 4),
            "turns_per_second": round(turns / elapsed, 1),
            "median_request_bytes": statistics.median(requests),
            "median_response_bytes": statistics.median(responses),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/reference-trade.toml"))
    parser.add_argument("--larger-settlements", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=25)
    parser.add_argument("--turns", type=int, default=300)
    args = parser.parse_args()
    reference = tomllib.loads(args.scenario.read_text(encoding="utf-8"))
    total_turns = args.warmup + args.turns
    if args.warmup < 0 or args.turns <= 0 or total_turns > reference["turn_limit"]:
        parser.error("choose nonnegative warmup and positive turns within the scenario limit")
    if args.larger_settlements <= len(reference["settlements"]):
        parser.error("the larger scenario must have more settlements than the reference")
    rules = (args.scenario.parent / reference["rules_directory"]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        larger = _write_larger_scenario(Path(directory), rules, args.larger_settlements, total_turns)
        print(json.dumps({
            "reference": _measure(args.bridge, args.scenario, args.warmup, args.turns),
            "larger": _measure(args.bridge, larger, args.warmup, args.turns),
        }, indent=2))


if __name__ == "__main__":
    main()
