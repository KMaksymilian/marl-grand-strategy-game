"""Reproducible, resumable headless experiments on the shared turn contract."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import file_digest, sha256
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile, TemporaryDirectory
import tomllib

from ..environment import DualRoleEnvironment
from ..episodes.metrics import TurnEvaluator
from ..orchestrator import EpisodeOrchestrator
from ..policies.assignment import AssignmentPolicy
from .parameters import materialize_scenario
from .policies import make_agents


def digest_json(value) -> str:
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(
            json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Case:
    scenario: Path
    seed: int
    turns: int
    nation: tuple[str, ...]
    settlement: tuple[str, ...]
    rotation: int = 0
    policy_seed: int = 17

    @property
    def identity(self) -> dict:
        return {
            **asdict(self),
            "scenario": self.scenario.name,
            "scenario_sha256": digest_file(self.scenario),
        }


def _seat_profiles(observations, roster: tuple[str, ...], rotation: int) -> dict[int, str]:
    if not roster or len(roster) > len(observations):
        raise ValueError(f"{len(roster)} profiles for {len(observations)} starting seats")
    return {
        actor_id: roster[(index + rotation) % len(roster)]
        for index, actor_id in enumerate(sorted(observations))
    }


class _EconomyTrail:
    def __init__(self, opening):
        self.opening_buildable_tiles = sum(tile["buildable"] for tile in opening["territory"])
        self.projects = {}
        self.construction_rejections = Counter()
        self.staffed_buildings = {}
        self.first_produced_turn = {}
        self.produced = Counter()

    def record_decision(self, actions, results, turn):
        for result in results:
            action = actions[result["index"]]
            outcome = result["outcome"]
            effect = outcome.get("effect", {})
            if action["type"] == "construct":
                if outcome["status"] == "applied":
                    self.projects[effect["project_id"]] = {
                        "building_type": action["building_type"], "position": action["position"],
                        "queued_turn": turn,
                    }
                else:
                    self.construction_rejections[outcome["error"]["reason"]] += 1
            elif effect.get("effect") == "project_canceled":
                project = self.projects.get(effect["project_id"])
                if project is not None:
                    project["canceled_turn"] = turn

    def record_turn(self, observation, turn):
        report = observation["last_turn"]
        for field in ("completed", "failed"):
            for project_id in report[f"{field}_projects"]:
                project = self.projects.get(project_id)
                if project is not None:
                    project[f"{field}_turn"] = turn
        for building in observation["buildings"]:
            workers = building["current_workers"]
            if workers > 0:
                staffing = self.staffed_buildings.setdefault(building["building_id"], {
                    "building_type": building["building_type"], "position": building["position"],
                    "first_staffed_turn": turn, "peak_workers": workers,
                })
                staffing["peak_workers"] = max(workers, staffing["peak_workers"])
        for material, units in report["produced"].items():
            if units > 0:
                self.first_produced_turn.setdefault(material, turn)
                self.produced[material] += units

    def summary(self):
        return {
            "opening_buildable_tiles": self.opening_buildable_tiles,
            "construction_projects": {str(key): value for key, value in self.projects.items()},
            "construction_rejections": dict(self.construction_rejections),
            "staffed_buildings": {str(key): value for key, value in self.staffed_buildings.items()},
            "first_production_turn": min(self.first_produced_turn.values(), default=None),
            "first_produced_turn": self.first_produced_turn,
            "produced": dict(self.produced),
        }


def _capital_positions(scenario: Path, observations) -> dict:
    with scenario.open("rb") as stream:
        starts = {row["province"]: row for row in tomllib.load(stream).get("settlements", ())}
    capitals = {}
    for actor, observation in observations.items():
        capital = starts[observation["province_id"]].get("capital")
        if capital is None:
            # The domain chooses the first non-ocean tile in row-major province order.
            land = (tile["position"] for tile in observation["territory"] if tile["elevation"] != "ocean")
            capital = min(land, key=lambda position: (position["y"], position["x"]))
        capitals[actor] = capital
    return capitals


class _Statistics:
    def __init__(self, opening, assignments, basket: dict | None):
        self.basket = basket if basket is not None else {
            str(actor): dict(observation["needs_per_turn"])
            for actor, observation in opening.settlement_observations.items()
        }
        self.initial_population = sum(o["population"] for o in opening.settlement_observations.values())
        self.population = self.initial_population
        self.min_population = self.initial_population
        self.assignments = assignments
        self.series = defaultdict(list)
        self.totals = Counter()
        self.materials = defaultdict(Counter)
        self.by_profile = defaultdict(Counter)
        self.by_seat = defaultdict(Counter)
        self.effects = Counter()
        self.invariants = set()
        self.shortages = Counter()
        self.longest_shortage = 0
        self.evaluator = TurnEvaluator()
        self.economies = {
            actor: _EconomyTrail(observation) for actor, observation in opening.settlement_observations.items()
        }

    def collect(self, record):
        result = record.result
        rows = self.evaluator.evaluate(record.intent, result)
        closing = result.state
        self.population = sum(o["population"] for o in closing.settlement_observations.values())
        self.min_population = min(self.min_population, self.population)
        fixed_scores = []
        for actor_key, demands in self.basket.items():
            positive = {material: demand for material, demand in demands.items() if demand > 0}
            if not positive:
                continue
            actor = int(actor_key)
            observation = closing.settlement_observations.get(actor)
            consumed = observation["last_turn"]["population_consumed"] if observation else {}
            score = mean(min(consumed.get(material, 0) / demand, 1) for material, demand in positive.items())
            fixed_scores.append(score)
            self.shortages[actor] = self.shortages[actor] + 1 if score < 0.5 else 0
            self.longest_shortage = max(self.longest_shortage, self.shortages[actor])
            profile = self.assignments.settlement.get(actor, "balanced")
            counters = self.by_profile["settlement:" + profile]
            counters["basket_score"] += score
            counters["basket_samples"] += 1
            self.by_seat[actor]["basket_score"] += score
            self.by_seat[actor]["basket_samples"] += 1
        self.series["fixed_fulfillment"].extend(fixed_scores)
        self.series["turn_fulfillment"].append(mean(fixed_scores) if fixed_scores else 0)

        for row in rows:
            scope, metric, value = row["scope"], row["metric"], row["value"]
            if value is None:
                continue
            if not isfinite(value):
                self.invariants.add("nonfinite_metric")
            if scope == "scenario" and metric in ("market_trades", "owner_changes", "extinct_nations"):
                self.totals[metric] += value
            if scope == "settlement" and metric in (
                "produced", "population_consumed", "project_consumed", "production_consumed",
                "market_trade_units", "trade_received", "production_tax",
            ):
                if row["material"] is not None:
                    self.materials[metric][row["material"]] += value
            if scope in ("nation", "settlement") and metric.startswith("commands_"):
                roster = getattr(self.assignments, scope)
                profile = roster.get(row["actor_id"], "balanced")
                self.by_profile[f"{scope}:{profile}"][metric] += value
                self.totals[metric] += value
            if scope == "operations" and metric in ("choice:timeout", "choice:backend_error", "choice:invalid_output"):
                self.totals[metric] += value

        for decisions in (*result.nation_decisions, *result.settlement_decisions):
            for action in decisions.results:
                outcome = action["outcome"]
                if outcome["status"] == "applied":
                    effect = outcome["effect"]
                    self.effects[effect["effect"]] += 1
                else:
                    self.totals["rejected:" + outcome["error"]["reason"]] += 1
        submitted = {decision.settlement_id: decision.actions for decision in record.intent.request.settlement_decisions}
        for decision in result.settlement_decisions:
            self.economies[decision.settlement_id].record_decision(
                submitted[decision.settlement_id], decision.results, closing.turn,
            )
        for observation in closing.nation_observations.values():
            report = observation["last_turn"]
            # A battle can appear for multiple participants.
            self.totals["battle_participations"] += len(report["military"]["battles"])
            self.totals["diplomatic_events"] += len(report["diplomacy"])
        for actor, observation in closing.settlement_observations.items():
            self.economies[actor].record_turn(observation, closing.turn)
            inventory = observation["inventory"]
            stored = sum(inventory["stored"].values())
            if min(inventory["stored"].values(), default=0) < 0:
                self.invariants.add("negative_inventory")
            if stored != inventory["stored_total"]:
                self.invariants.add("inconsistent_inventory_total")
            if stored > inventory["capacity"]:
                self.totals["over_capacity_samples"] += 1
            self.totals["warehouse_samples"] += 1
            self.totals["full_warehouse_samples"] += stored >= inventory["capacity"]
            report = observation["last_turn"]
            for metric in ("completed_projects", "failed_projects"):
                self.totals[metric] += len(report[metric])
            self.materials["lost"].update(report["lost"])

    def summary(self, state) -> dict:
        turns = state.turn
        scores = sorted(self.series["fixed_fulfillment"])
        trend = self.series["turn_fulfillment"]
        window = max(1, turns // 3)
        return {
            "turns": turns,
            "fixed_basket": self.basket,
            "fulfillment": mean(scores) if scores else 0,
            "fulfillment_p10": scores[ceil(len(scores) / 10) - 1] if scores else 0,
            "severe_shortage_fraction": sum(value < 0.5 for value in scores) / len(scores) if scores else 1,
            "longest_severe_shortage_turns": self.longest_shortage,
            "early_fulfillment": mean(trend[:window]),
            "late_fulfillment": mean(trend[-window:]),
            "population_ratio": self.population / self.initial_population,
            "minimum_population_ratio": self.min_population / self.initial_population,
            "totals": dict(self.totals),
            "materials": {key: dict(values) for key, values in self.materials.items()},
            "by_profile": {key: dict(values) for key, values in self.by_profile.items()},
            "settlement_fulfillment": {
                str(actor): counts["basket_score"] / counts["basket_samples"]
                for actor, counts in self.by_seat.items()
            },
            "nation_settlements": {
                str(actor): len(observation["settlements"]) for actor, observation in state.nation_observations.items()
            },
            "effects": dict(self.effects),
            "invariants": sorted(self.invariants),
            "economy_by_settlement": {str(actor): trail.summary() for actor, trail in self.economies.items()},
        }


class Experiment:
    def __init__(self, bridge: Path, output: Path, workers: int):
        if workers < 1:
            raise ValueError("workers must be positive")
        self.bridge = bridge.resolve(strict=True)
        self.output = output.resolve()
        self.workers = workers
        self.output.mkdir(parents=True, exist_ok=True)
        package = Path(__file__).resolve().parents[1]
        self.implementation = digest_json({
            str(path.relative_to(package)): digest_file(path) for path in package.rglob("*.py")
        })
        self.bridge_digest = digest_file(self.bridge)

    def run(self, rules: Path, rules_hash: str, cases: list[Case], references=None) -> list[dict]:
        if references is not None and len(references) != len(cases):
            raise ValueError("candidate cases and reference cases must match")
        baskets = [None] * len(cases)
        if references is not None:
            for index, (case, row) in enumerate(zip(cases, references, strict=True)):
                expected, actual = case.identity, row["identity"]["case"]
                match = ("scenario_sha256", "seed", "turns", "rotation", "policy_seed")
                if any(expected[key] != actual[key] for key in match):
                    raise ValueError("fixed basket does not match the paired scenario, seeds and horizon")
                baskets[index] = row["metrics"]["fixed_basket"]
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            return list(executor.map(
                lambda item: self._run_case(rules, rules_hash, *item), zip(cases, baskets, strict=True)
            ))

    def _run_case(self, rules: Path, rules_hash: str, case: Case, basket) -> dict:
        identity = {
            "case": case.identity,
            "implementation": self.implementation,
            "bridge": self.bridge_digest,
            "rules": rules_hash,
            "reference_basket": basket,
        }
        path = self.output / "runs" / (digest_json(identity) + ".json")
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory(dir=self.output) as directory:
            scenario = Path(directory) / "scenario.toml"
            materialize_scenario(case.scenario, scenario, rules, turn_limit=case.turns)
            with DualRoleEnvironment(self.bridge, scenario) as environment:
                opening = environment.reset(case.seed)
                capitals = _capital_positions(scenario, opening.settlement_observations)
                nations, settlements = make_agents(rules, capital_positions=capitals)
                assignments = AssignmentPolicy(
                    _seat_profiles(opening.nation_observations, case.nation, case.rotation),
                    _seat_profiles(opening.settlement_observations, case.settlement, case.rotation),
                    {"nation": "balanced", "settlement": "balanced"},
                )
                orchestrator = EpisodeOrchestrator(
                    environment, assignments, nation_agents=nations, settlement_agents=settlements,
                    policy_seed=case.policy_seed,
                )
                stats = _Statistics(opening, assignments, basket)
                state = opening
                while not state.episode_ended:
                    record = orchestrator.run_turn(state)
                    if record.result is None or record.outcome_hook_errors:
                        raise RuntimeError(f"{case.scenario.name}, seed {case.seed}, turn {state.turn}: "
                                           f"{record.failure or record.outcome_hook_errors}")
                    if any(choice.status == "timeout" for choice in record.intent.choices):
                        raise RuntimeError(f"policy timed out on {case.scenario.name} seed {case.seed}, "
                                           f"turn {state.turn}; completed cases are available for resume")
                    stats.collect(record)
                    state = record.result.state
                if state.turn != case.turns:
                    raise ValueError("bridge ended before the requested turn limit")
                row = {"identity": identity, "assignments": {
                    "nation": {str(actor): profile for actor, profile in assignments.nation.items()},
                    "settlement": {str(actor): profile for actor, profile in assignments.settlement.items()},
                }, "metrics": stats.summary(state)}
        write_json(path, row)
        return row
