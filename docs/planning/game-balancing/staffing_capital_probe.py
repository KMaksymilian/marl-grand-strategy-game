"""Measure capital placement and opening site quality before invoking policies."""

import argparse
from collections import Counter
import csv
import json
from itertools import combinations
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import tomllib

from ml_brain.balancing.parameters import materialize_rules, rules_digest, write_toml
from ml_brain.balancing.runner import digest_file, write_json
from ml_brain.environment import BridgeError, DualRoleEnvironment

from .bakery_study_metrics import StudyReservation
from .investment_experiment import reserve_starts


FIXED_PAIR = (1, 3)


def _scenario(source, destination, rules, provinces):
    scenario = tomllib.loads(source.read_text(encoding="utf-8"))
    scenario["rules_directory"] = rules.resolve().as_posix()
    for settlement, province in zip(scenario["settlements"], provinces, strict=True):
        settlement["province"] = province
    write_toml(destination, scenario)
    return destination


def _scan_pair(bridge, scenario, seeds):
    records = []
    with DualRoleEnvironment(bridge, scenario) as environment:
        for seed in seeds:
            try:
                opening = environment.reset(seed)
            except BridgeError as error:
                reason = re.search(r"NoCapitalSite\((\d+)\)$", str(error))
                if reason is None:
                    raise
                records.append({"capital_failure_province": int(reason[1])})
                continue
            if len(opening.settlement_observations) != 2 or len(opening.nation_observations) != 2:
                raise ValueError(f"{scenario.name} seed {seed}: expected two settlements and two nations")

            sites = StudyReservation("baseline")
            for observation in opening.settlement_observations.values():
                sites.record_opening(observation, None)
            records.append({
                "sites": {
                    observation["province_id"]: sites.opening[actor]
                    for actor, observation in opening.settlement_observations.items()
                }
            })
    return records


def _summarize(seeds, by_pair):
    def quality(opening, predicate):
        return "sites" in opening and all(predicate(site) for site in opening["sites"].values())

    criteria = {
        "reset": lambda site: True,
        "both_distinct_legal_chain": lambda site: site["has_distinct_legal_chain"],
        "both_distinct_productive_chain": lambda site: site["has_distinct_productive_chain"],
    }
    fixed = by_pair[FIXED_PAIR]
    alternatives = list(zip(*by_pair.values(), strict=True))
    summary = {
        "first_capital_failure": dict(Counter(
            row["capital_failure_province"] for row in fixed if "capital_failure_province" in row
        )),
        "eligible_pair_count_by_map": dict(Counter(
            sum("sites" in row for row in rows) for rows in alternatives
        )),
        "legal_resets_by_pair": {
            "/".join(map(str, pair)): sum("sites" in row for row in rows)
            for pair, rows in by_pair.items()
        },
        "criteria": {},
    }
    for name, predicate in criteria.items():
        fixed_flags = [quality(row, predicate) for row in fixed]
        flexible_flags = [any(quality(row, predicate) for row in rows) for rows in alternatives]
        retry = {}
        for attempts in (1, 4, 8, 16, 32, 64):
            windows = len(seeds) - attempts + 1
            retry[attempts] = {
                "windows": windows,
                "fixed": sum(any(fixed_flags[start:start + attempts]) for start in range(windows)),
                "any_pair": sum(any(flexible_flags[start:start + attempts]) for start in range(windows)),
            }
        summary["criteria"][name] = {
            "fixed_seeds": [seed for seed, passed in zip(seeds, fixed_flags, strict=True) if passed],
            "any_pair_seeds": [seed for seed, passed in zip(seeds, flexible_flags, strict=True) if passed],
            "consecutive_seed_retry": retry,
        }
    return summary


def _check_terrain(path, seeds, by_pair, province_count):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [{key: int(value) for key, value in row.items()} for row in csv.DictReader(stream)]
    terrain = {(row["seed"], row["province"]): row for row in rows}
    for pair, openings in by_pair.items():
        for seed, opening in zip(seeds, openings, strict=True):
            failure = next((province for province in pair if not terrain[seed, province]["land"]), None)
            if opening.get("capital_failure_province") != failure:
                raise ValueError(f"{seed} {pair}: reset and generated terrain disagree")
    failures = Counter()
    for seed, opening in zip(seeds, by_pair[FIXED_PAIR], strict=True):
        if (province := opening.get("capital_failure_province")) is None:
            continue
        tile_counts = terrain[seed, province]
        reason = "empty" if not tile_counts["tiles"] else (
            "ocean" if tile_counts["ocean"] == tile_counts["tiles"] else "nonfinite"
        )
        failures[f"{province}:{reason}"] += 1
    provinces = [terrain[seed, province] for seed in seeds for province in range(province_count)]
    return {
        "pair_resets_checked": len(seeds) * len(by_pair),
        "fixed_pair_failure_reasons": dict(failures),
        "land_provinces_per_map": dict(Counter(
            sum(terrain[seed, province]["land"] > 0 for province in range(province_count))
            for seed in seeds
        )),
        "empty_provinces": sum(not row["tiles"] for row in provinces),
        "nonfinite_tiles": sum(row["non_finite"] for row in provinces),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--starts", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--terrain-csv", type=Path, help="output of staffing_capital_terrain.rs")
    args = parser.parse_args()
    root = Path.cwd()
    source = root / "scenarios/game-balancing/generated.toml"
    configuration = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    baseline_digest = rules_digest(root)
    if configuration["version"] != 1 or configuration["source_rules"] != baseline_digest:
        raise ValueError("the saved candidate does not match the baseline rules")

    legacy = json.loads(args.starts.read_text(encoding="utf-8"))
    start, end = legacy["reset_scan"][0]["start"], legacy["reset_scan"][-1]["end"]
    seeds = range(start, end + 1)
    province_count = tomllib.loads(source.read_text(encoding="utf-8"))["map"]["province_count"]
    pairs = list(combinations(range(province_count), 2))
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        scenarios = {
            label: {
                pair: _scenario(source, scratch / f"{label}-{pair[0]}-{pair[1]}.toml", rules, pair)
                for pair in pairs
            }
            for label, rules in (("base", root), ("candidate", candidate))
        }
        fixed_scenarios = {label: paths[FIXED_PAIR] for label, paths in scenarios.items()}
        first = reserve_starts(args.bridge, fixed_scenarios, range(22000, 24000))
        second = reserve_starts(args.bridge, fixed_scenarios, range(first["end"] + 1, 24000))
        write_json(args.output / "fresh-starts.json", {
            "fresh": first["accepted"] + second["accepted"],
            "reset_scan": [first, second],
        })
        results = {
            label: {pair: _scan_pair(args.bridge, path, seeds) for pair, path in paths.items()}
            for label, paths in scenarios.items()
        }
        if results["base"] != results["candidate"]:
            raise ValueError("capital outcomes or opening sites differ by rules")
        summary = _summarize(seeds, results["base"])
        if args.terrain_csv:
            summary["terrain"] = _check_terrain(args.terrain_csv, seeds, results["base"], province_count)
        if summary["criteria"]["reset"]["fixed_seeds"] != legacy["holdout"]:
            raise ValueError("fixed scenario valid starts differ from the original manifest")
        write_json(args.output / "capital.json", {
            "bridge": digest_file(args.bridge),
            "scenario": digest_file(source),
            "rules": {"base": baseline_digest, "candidate": rules_digest(candidate)},
            "seeds": list(seeds),
            "summary": summary,
            "pairs": {"/".join(map(str, pair)): rows for pair, rows in results["base"].items()},
        })


if __name__ == "__main__":
    main()
