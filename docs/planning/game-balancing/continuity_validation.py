"""Compare a single policy method against 8530fd1 on fresh 500-turn pairs."""

import argparse
import ast
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack, nullcontext
import csv
from dataclasses import replace
from functools import lru_cache
from itertools import combinations
import json
from pathlib import Path
from statistics import mean
import subprocess
from tempfile import TemporaryDirectory
import tomllib
from unittest.mock import patch

from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_scenario, rules_digest
from ml_brain.environment import DualRoleEnvironment

from . import throughput_validation as throughput
from .throughput_controlled import FOOD, references


REFERENCE = "8530fd1"
COUNTS = {"feasible": 8, "no_plantation": 4}
SEED_RANGE = range(32000, 33000)
AUTHORED_SEEDS = (33001, 33007)
MODES = ("current", "proposed")


def scan(bridge, rules, scratch):
    source = throughput.MAPS / "generated.toml"
    count = tomllib.loads(source.read_text(encoding="utf-8"))["map"]["province_count"]
    counts = Counter()
    attempts = Counter()
    selected = []
    with ExitStack() as stack:
        environments = {
            pair: stack.enter_context(DualRoleEnvironment(bridge, throughput.generated_scenario(
                source, scratch / f"scan-{pair[0]}-{pair[1]}.toml", rules["base"], pair,
            )))
            for pair in combinations(range(count), 2)
        }
        for seed in SEED_RANGE:
            for pair, environment in environments.items():
                state, failure = throughput.try_reset(environment, seed)
                attempts["base_reset"] += 1
                if failure is not None:
                    attempts["base_capital_failure"] += 1
                    continue
                quality = throughput.site_quality(state)
                group = throughput.classify(quality)
                if counts[group] >= COUNTS.get(group, 0):
                    continue
                path = throughput.generated_scenario(
                    source, scratch / f"audit-{seed}-{pair[0]}-{pair[1]}.toml", rules["saved"], pair,
                )
                with DualRoleEnvironment(bridge, path) as audit:
                    audited, failure = throughput.try_reset(audit, seed)
                attempts["saved_reset"] += 1
                if failure is not None:
                    attempts["saved_capital_failure"] += 1
                    continue
                saved_quality = throughput.site_quality(audited)
                if throughput.classify(saved_quality) != group:
                    continue
                selected.append({"group": group, "seed": seed, "provinces": pair,
                                 "opening_sites": {"base": quality, "saved": saved_quality}})
                counts[group] += 1
                break
            if counts == COUNTS:
                return {"seed_range": [SEED_RANGE.start, SEED_RANGE.stop], "selected": selected,
                        "authored_seeds": AUTHORED_SEEDS, "attempts": attempts}
    raise ValueError(f"fresh seed range exhausted: {counts}")


def load_manifest(path):
    manifest = json.loads(path.read_text(encoding="utf-8"))
    selected = manifest["selected"]
    seeds = [row["seed"] for row in selected]
    if (Counter(row["group"] for row in selected) != COUNTS or seeds != sorted(set(seeds))
            or any(seed not in SEED_RANGE for seed in seeds)
            or tuple(manifest["authored_seeds"]) != AUTHORED_SEEDS):
        raise ValueError("unexpected validation starts")
    return manifest


@lru_cache(maxsize=1)
def policy_methods(symbol, candidate):
    path = Path(policies.__file__)
    before = subprocess.check_output(
        ["git", "show", f"{REFERENCE}:ml_brain/balancing/policies.py"], text=True, encoding="utf-8",
    )
    old, new = (ast.parse(source) for source in (before, path.read_text(encoding="utf-8")))
    if not symbol:
        if ast.dump(old) != ast.dump(new):
            raise ValueError(f"policy differs from {REFERENCE} in the identity comparison")
        return {mode: None for mode in MODES}
    class_name, name = symbol.split(".")
    owner = getattr(policies, class_name)

    def remove_method(tree):
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
        method_node = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
        cls.body.remove(method_node)
        return method_node

    def compile_method(node, source):
        namespace = vars(policies).copy()
        exec(compile(ast.Module(body=[node], type_ignores=[]), source, "exec"), namespace)
        return owner, name, namespace[name]

    previous = remove_method(old)
    checkout = remove_method(new)
    if ast.dump(old) != ast.dump(new) or (candidate and ast.dump(previous) != ast.dump(checkout)):
        raise ValueError(f"checkout changes extend beyond the intended {symbol} comparison")
    if candidate:
        tree = ast.parse(candidate.read_text(encoding="utf-8"))
        if len(tree.body) == 1 and isinstance(tree.body[0], ast.FunctionDef) and tree.body[0].name == name:
            proposed = tree.body[0]
        else:
            proposed = remove_method(tree)
            if ast.dump(old) != ast.dump(tree):
                raise ValueError(f"candidate changes extend beyond {symbol}")
        patch_proposed = compile_method(proposed, str(candidate))
    else:
        proposed, patch_proposed = checkout, None
    if ast.dump(previous) == ast.dump(proposed):
        raise ValueError(f"{symbol} matches {REFERENCE}; use --control for an identity comparison")
    return {"current": compile_method(previous, f"{REFERENCE}:policies.py"), "proposed": patch_proposed}


class Measurements(throughput.Measurements):
    def collect(self, before, state):
        super().collect(before, state)
        obs = state.settlement_observations
        windows = ("full", "tail") if state.turn > throughput.TURNS - 100 else ("full",)
        for actor, basket in self.basket.items():
            consumed = obs.get(actor, {}).get("last_turn", {}).get("population_consumed", {})
            for good in FOOD:
                if good in basket:
                    coverage = min(1, consumed.get(good, 0) / basket[good])
                    for window in windows:
                        self.windows[window][f"fixed_{good}"] += coverage
                        self.windows[window][f"fixed_{good}_samples"] += 1

    def summary(self, state):
        result = super().summary(state)
        for window in self.windows:
            metrics = result[window]
            for good in FOOD:
                key = f"fixed_{good}"
                metrics[key] = metrics.get(key, 0) / max(1, metrics.get(f"{key}_samples", 0))
            metrics["fixed_food"] = mean(metrics[f"fixed_{good}"] for good in FOOD)
            metrics["net_food"] = sum(metrics.get(f"net_{good}", 0) for good in FOOD)
        return result


def cases(manifest):
    for group, case, provinces in throughput.cases(manifest):
        seed = {31001: AUTHORED_SEEDS[0], 31007: AUTHORED_SEEDS[1]}.get(case.seed, case.seed)
        yield group, replace(case, seed=seed), provinces


def paired_episode(bridge, output, rules, identity, item, symbol, candidate):
    group, case, provinces = item
    metadata = {**identity, "case": case.identity, "group": group, "provinces": provinces}
    path = output / "runs" / (runner.digest_json(metadata) + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    methods = policy_methods(symbol, candidate)
    with TemporaryDirectory(dir=output) as directory:
        dest = Path(directory) / "scenario.toml"
        if provinces:
            scenario = throughput.generated_scenario(case.scenario, dest, rules, provinces)
        else:
            scenario = materialize_scenario(case.scenario, dest, rules, turn_limit=throughput.TURNS)
        results = {}
        for mode in MODES:
            method = patch.object(*methods[mode]) if methods[mode] else nullcontext()
            with method, patch.object(throughput, "Measurements", Measurements):
                results[mode] = throughput.episode(bridge, scenario, rules, case)
    if any(results["current"][key] != results["proposed"][key] for key in ("opening", "assignments")):
        raise ValueError(f"opening or assignments differ in {metadata}")
    if symbol is None and results["current"] != results["proposed"]:
        raise ValueError(f"identity control diverged in {metadata}")
    row = {"identity": metadata, "results": results}
    runner.write_json(path, row)
    return row


WINDOW_FIELDS = (
    "fixed_Grain", "fixed_Bread", "fixed_food", "Grain", "Bread", "food", "basket", "nonfood",
    "population_mean", "net_produced", "net_food", "net_Grain", "net_Bread", "lost", "lost_Grain", "lost_Bread",
    "food_loss_share", "trades", "trade_units",
)
TOP_FIELDS = ("final_population", "minimum_population", "invalid_choices")
METRICS = (*TOP_FIELDS, *(f"{window}.{field}" for window in ("full", "tail") for field in WINDOW_FIELDS))
AGGREGATIONS = {"mean": mean, "min": min, "max": max, "sum": sum}


def metric(episode, name):
    section, separator, field = name.partition(".")
    return episode[section].get(field, 0) if separator else episode[section]


def pair_change(row, name, comparison="difference"):
    current, proposed = (metric(row["results"][mode], name) for mode in MODES)
    if comparison == "ratio":
        if current == proposed == 0:
            return 1
        if current == 0:
            raise ValueError(f"zero baseline for ratio of {name}; use differences")
        return proposed / current
    return proposed - current


def load_criteria(path):
    criteria = json.loads(path.read_text(encoding="utf-8"))["criteria"]
    names = [entry["name"] for entry in criteria]
    if not names or len(set(names)) != len(names):
        raise ValueError("gate names must be nonempty and unique")
    for entry in criteria:
        if (entry["metric"] not in METRICS or entry["aggregation"] not in AGGREGATIONS
                or entry.get("comparison", "difference") not in ("difference", "ratio")
                or not {"minimum", "maximum"} & entry.keys()
                or not set(entry.get("groups", ())) <= {*COUNTS, *throughput.AUTHORED}
                or not set(entry.get("rules", ())) <= {"base", "saved"}):
            raise ValueError(f"invalid gate: {entry}")
    return criteria


def summarize(rows, criteria):
    cohorts = defaultdict(list)
    for row in rows:
        identity = row["identity"]
        cohorts[identity["group"], identity["rules_label"]].append(row)
    summary = {}
    for (group, rules), pairs in sorted(cohorts.items()):
        means = {mode: {name: mean(metric(row["results"][mode], name) for row in pairs)
                        for name in METRICS} for mode in MODES}
        weakest = min(pairs, key=lambda row: (pair_change(row, "tail.fixed_food"), pair_change(row, "full.basket")))
        weakest_values = {
            mode: {name: metric(weakest["results"][mode], name) for name in METRICS} for mode in MODES
        }
        gates = {}
        for entry in criteria:
            if group not in entry.get("groups", [group]) or rules not in entry.get("rules", [rules]):
                continue
            observed = AGGREGATIONS[entry["aggregation"]](
                pair_change(row, entry["metric"], entry.get("comparison", "difference")) for row in pairs
            )
            gates[entry["name"]] = {
                **entry, "observed": observed,
                "pass": entry.get("minimum", float("-inf")) - 1e-12 <= observed
                <= entry.get("maximum", float("inf")) + 1e-12,
            }
        summary.setdefault(group, {})[rules] = {
            "pairs": len(pairs), "means": means, "weakest_pair": {**weakest["identity"]["case"],
                "provinces": weakest["identity"]["provinces"], "results": weakest_values}, "gates": gates,
        }
    return {"groups": summary, "gates_passed": all(gate["pass"] for group in summary.values()
            for rule in group.values() for gate in rule["gates"].values())}


def export(output, rows):
    flat = []
    for row in rows:
        identity = row["identity"]
        case = identity["case"]
        for mode, result in row["results"].items():
            flat.append({"group": identity["group"], "rules": identity["rules_label"], "mode": mode,
                         "scenario": case["scenario"], "seed": case["seed"], "rotation": case["rotation"],
                         "provinces": identity["provinces"] or "", "opening": result["opening"],
                         **{name: metric(result, name) for name in METRICS}})
    with (output / "continuity-pairs.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=flat[0], delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(flat)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--starts", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scan-only", action="store_true")
    version = parser.add_mutually_exclusive_group()
    version.add_argument("--method", help="compare one edited Class.method with its 8530fd1 implementation")
    version.add_argument("--control", action="store_true", help="compare identical 8530fd1 policies")
    parser.add_argument("--candidate", type=Path, help="comparison method or policies.py in a separate Python file")
    parser.add_argument("--gates", type=Path, help="frozen acceptance criteria JSON")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        if args.scan_only:
            manifest = scan(args.bridge.resolve(), rules, scratch)
            runner.write_json(args.output / "continuity-starts.json", manifest)
            print(f"Selected {len(manifest['selected'])} fresh starts: {manifest['attempts']}", flush=True)
            return
        if not (args.starts and args.gates and (args.method or args.control)):
            parser.error("comparison needs --starts, --gates and either --method or --control")
        manifest = load_manifest(args.starts)
        criteria = load_criteria(args.gates)
        if args.candidate and not args.method:
            parser.error("--candidate requires --method")
        policy_methods(args.method, args.candidate)
        implementation = runner.Experiment(args.bridge, args.output, args.workers)
        identity = {
            "bridge": implementation.bridge_digest, "policy": implementation.implementation,
            "reference": REFERENCE, "method": args.method, "starts": runner.digest_file(args.starts),
            "candidate": runner.digest_file(args.candidate) if args.candidate else None,
            "gates": runner.digest_file(args.gates),
            "study": [runner.digest_file(Path(source)) for source in (__file__, throughput.__file__)],
        }
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            tasks = [pool.submit(paired_episode, implementation.bridge, args.output, rules_path,
                                 {**identity, "rules_label": label, "rules": rules_digest(rules_path)}, item,
                                 args.method, args.candidate)
                     for label, rules_path in rules.items() for item in cases(manifest)]
            for count, future in enumerate(as_completed(tasks), 1):
                future.result()
                if count % 4 == 0 or count == len(tasks):
                    print(f"Completed {count}/{len(tasks)} matched pairs", flush=True)
            rows = [future.result() for future in tasks]
    export(args.output, rows)
    runner.write_json(args.output / "continuity-validation.json", rows)
    summary = summarize(rows, criteria)
    runner.write_json(args.output / "continuity-decision.json", {**identity, **summary})
    print(f"Acceptance gates {'passed' if summary['gates_passed'] else 'failed'}", flush=True)


if __name__ == "__main__":
    main()
