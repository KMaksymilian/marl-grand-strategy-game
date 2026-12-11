"""Pair the acd23c3 staffing method and the corrected method on the bakery study starts."""

import argparse
import ast
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_rules, materialize_scenario, rules_digest

from . import bakery_study
from .bootstrap_experiment import generated_cases


REFERENCE = "acd23c3"
MODES = ("baseline", "fixed")


def _reference_staffing():
    path = Path(policies.__file__)
    committed = subprocess.check_output(
        ["git", "show", f"{REFERENCE}:ml_brain/balancing/policies.py"], text=True, encoding="utf-8",
    )
    old, new = (ast.parse(source) for source in (committed, path.read_text(encoding="utf-8")))
    for tree in (old, new):
        heuristic = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                         and node.name == "SettlementHeuristic")
        method = next(node for node in heuristic.body if isinstance(node, ast.FunctionDef)
                      and node.name == "staffing")
        heuristic.body.remove(method)
        if tree is old:
            baseline = method
    if ast.dump(old) != ast.dump(new):
        raise ValueError("the policy differs from acd23c3 beyond SettlementHeuristic.staffing")
    namespace = vars(policies).copy()
    exec(compile(ast.Module(body=[baseline], type_ignores=[]), f"{REFERENCE}:policies.py", "exec"), namespace)
    return namespace["staffing"]


def _is_replay(identity):
    case = identity["case"]
    return identity["rules_label"] == "base" and case["seed"] == 20188 and case["rotation"] == 1


def _trace_staffing(method, trace):
    def staffing(agent, observation, plan, passive, reserve, construction=None):
        if observation.get("turn") != 92 or sum("Clay" in recipe["outputs"] for _, recipe in plan) < 2:
            return method(agent, observation, plan, passive, reserve, construction)
        ledger = []

        def lines(frame, event, _arg):
            if frame.f_code is method.__code__:
                values = frame.f_locals
                if event == "line" and all(key in values for key in ("wanted", "building", "recipe", "targets")):
                    if "Clay" in values["recipe"]["outputs"]:
                        sample = [values["building"]["building_id"], values["wanted"].get("Clay"),
                                  len(values["targets"])]
                        if not ledger or ledger[-1] != sample:
                            ledger.append(sample)
                return lines
            return None

        previous = sys.gettrace()
        try:
            sys.settrace(lines)
            actions = method(agent, observation, plan, passive, reserve, construction)
        finally:
            sys.settrace(previous)
        trace.append({"actor": observation["settlement_id"], "clay_ledger": ledger, "staffing_actions": actions})
        return actions

    return staffing


class _Statistics(runner._Statistics):
    trace = None

    def collect(self, record):
        super().collect(record)
        if self.trace is not None and record.result.state.turn == 93:
            sent = {item.settlement_id: item.actions for item in record.intent.request.settlement_decisions}
            actual = {item.settlement_id: item.results for item in record.result.settlement_decisions}
            for entry in self.trace:
                entry["sent"] = sent.get(entry["actor"], ())
                entry["bridge_results"] = actual.get(entry["actor"], ())

    def summary(self, state):
        result = super().summary(state)
        for field in ("market_trade_units", "trade_received"):
            result["totals"].update({f"{field}:{material}": units for material, units in self.materials[field].items()})
        return result


def _pair(bridge, scenario, rules, case, identity, output):
    path = output / "runs" / (runner.digest_json(identity) + ".json")
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    episodes = {}
    basket = None
    for mode, method in zip(MODES, (_reference_staffing(), policies.SettlementHeuristic.staffing), strict=True):
        trace = [] if _is_replay(identity) else None
        staffing = _trace_staffing(method, trace) if trace is not None else method
        with (
            patch.object(_Statistics, "trace", trace),
            patch.object(runner, "_Statistics", _Statistics),
            patch.object(policies.SettlementHeuristic, "staffing", staffing),
        ):
            episode = bakery_study._episode(bridge, scenario, rules, case, "baseline", basket)
        episode["staffing_trace_93"] = trace
        if basket is None:
            basket = episode["fixed_basket"]
        elif any(episode[field] != episodes["baseline"][field]
                 for field in ("opening", "assignments", "turns", "fixed_basket")):
            raise ValueError("paired runs have different openings, assignments, horizons or baskets")
        episodes[mode] = episode
    result = {"identity": identity, "episodes": episodes}
    runner.write_json(path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--starts", required=True, type=Path)
    parser.add_argument("--fresh", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--replay", action="store_true", help="run only seed 20188, base rules, rotation 1")
    args = parser.parse_args()
    root = Path.cwd()
    scenarios = root / "scenarios/game-balancing"
    cohorts = bakery_study._cohorts(args.starts, scenarios)
    if args.replay:
        cohorts = {"replay": [case for case in cohorts["holdout"] if case.seed == 20188 and case.rotation == 1]}
    if args.fresh:
        seeds = json.loads(args.fresh.read_text(encoding="utf-8"))["fresh"]
        if len(seeds) != 8 or sorted(set(seeds)) != seeds or seeds[0] < 22000:
            raise ValueError("expected eight distinct ascending fresh seeds from 22000 onward")
        cohorts["fresh"] = generated_cases(scenarios / "generated.toml", seeds)
    configuration = json.loads(Path(__file__).with_name("configuration.json").read_text(encoding="utf-8"))
    base_digest = rules_digest(root)
    if configuration["version"] != 1 or configuration["source_rules"] != base_digest:
        raise ValueError("the saved candidate does not match the baseline rules")
    experiment = runner.Experiment(args.bridge, args.output, args.workers)
    implementation = runner.digest_json([
        experiment.implementation,
        *(runner.digest_file(Path(module)) for module in (
            __file__, bakery_study.__file__, bakery_study.bakery_study_metrics.__file__,
        )),
    ])
    with TemporaryDirectory(dir=experiment.output) as directory, ProcessPoolExecutor(args.workers) as executor:
        scratch = Path(directory)
        candidate = materialize_rules(root, scratch / "rules", configuration["overrides"])
        futures = {}
        for label, rules, digest in (("base", root, base_digest), ("candidate", candidate, rules_digest(candidate))):
            if args.replay and label != "base":
                continue
            sources = {case.scenario for cases in cohorts.values() for case in cases}
            materialized = {
                source: materialize_scenario(source, scratch / label / source.name, rules, turn_limit=bakery_study.TURNS)
                for source in sorted(sources)
            }
            for cohort, cases in cohorts.items():
                for case in cases:
                    identity = {
                        "cohort": cohort, "rules_label": label, "rules": digest, "case": case.identity,
                        "bridge": experiment.bridge_digest, "implementation": implementation, "reference": REFERENCE,
                    }
                    task = executor.submit(_pair, experiment.bridge, materialized[case.scenario], rules, case,
                                           identity, experiment.output)
                    futures[task] = len(futures)
        completed = {cohort: {} for cohort in cohorts}
        for count, future in enumerate(as_completed(futures), start=1):
            pair = future.result()
            identity = pair["identity"]
            completed[identity["cohort"]][futures[future]] = pair
            print(f"{count}/{len(futures)} {identity['cohort']} {identity['rules_label']} "
                  f"{identity['case']['scenario']} seed {identity['case']['seed']} "
                  f"rotation {identity['case']['rotation']}", flush=True)
    for cohort, ordered in completed.items():
        pairs = [ordered[index] for index in sorted(ordered)]
        runner.write_json(experiment.output / f"{cohort}.json", {"pairs": pairs})
        with patch.object(bakery_study, "MODES", MODES):
            bakery_study._export(experiment.output / f"{cohort}.csv", pairs)


if __name__ == "__main__":
    main()
