"""Plan and report controlled dual-role comparisons."""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from statistics import mean
import tomllib
from typing import Literal

from ..policies.assignment import AssignmentPolicy
from ml_brain.connection.contracts import JsonObject, Role, TurnState
from ml_brain.connection.environment import BridgeError, BridgeStartupError
from ml_brain.evaluation.metrics import MATERIAL_SERIES_PREFIX, METRIC_VERSION, Scope
from ml_brain.connection.orchestrator import EpisodeSummary

MetricValues = Mapping[tuple[Scope, int | None, str, str | None], float | int | None]
MetricDeltas = dict["MetricSelection", list[float]]
RunEpisode = Callable[["RunSpec"], EpisodeSummary | None]


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    path: Path
    turn_limit: int
    sha256: str


@dataclass(frozen=True)
class RunSpec:
    scenario: Scenario
    split: Literal["validation", "test"]
    scenario_seed: int
    policy_seed: int
    revision: str
    variant: str
    assignments: AssignmentPolicy
    metric_version: int = METRIC_VERSION


@dataclass(frozen=True)
class MetricSelection:
    """Select a series at the final turn, under its original scope and units."""

    metric: str
    scope: Scope = "scenario"
    actor_id: int | None = None
    material: str | None = None

    @property
    def key(self) -> tuple[Scope, int | None, str, str | None]:
        """Return the composite key used to look up this metric series."""
        return self.scope, self.actor_id, self.metric, self.material


@dataclass(frozen=True)
class PairedExperimentRunner:
    """Both variants share a scenario and seeds, and differ at one actor ID.

    The caller creates a fresh environment and agent instances for every run.
    Callback results are checked against the requested horizon and assignments.
    """

    scenarios: tuple[Scenario, ...]
    validation_seeds: tuple[int, ...]
    test_seeds: tuple[int, ...]
    policy_seed: int
    revision: str
    baseline: AssignmentPolicy
    changed_role: Role
    changed_actor: int
    changed_agent: str
    baseline_id: str = "baseline"
    alternative_id: str = "alternative"

    def __post_init__(self) -> None:
        """Validate scenarios, disjoint seed splits and the single effective assignment change."""
        if not self.scenarios or len({scenario.scenario_id for scenario in self.scenarios}) != len(self.scenarios):
            raise ValueError("the comparison requires unique scenario IDs")
        if type(self.policy_seed) is not int or not self.revision:
            raise ValueError("the comparison requires a policy seed and revision")
        for seeds in (self.validation_seeds, self.test_seeds):
            if (not seeds or len(set(seeds)) != len(seeds)
                or any(type(seed) is not int or not 0 <= seed < 2**64 for seed in seeds)):
                raise ValueError("each split requires unique unsigned 64-bit scenario seeds")
        if set(self.validation_seeds) & set(self.test_seeds):
            raise ValueError("validation and test seeds must be disjoint")
        if self.changed_role not in ("nation", "settlement"):
            raise ValueError("the changed assignment must name a valid role")
        baseline = getattr(self.baseline, self.changed_role).get(
            self.changed_actor, self.baseline.defaults.get(self.changed_role)
        )
        if (type(self.changed_actor) is not int or not 0 <= self.changed_actor < 2**32
            or not self.changed_agent or self.changed_agent == baseline):
            raise ValueError("the alternative must change one effective assignment")
        if not self.baseline_id or not self.alternative_id or self.baseline_id == self.alternative_id:
            raise ValueError("the comparison requires two distinct variant IDs")

    @classmethod
    def from_toml(cls, path: str | Path, *, revision: str) -> "PairedExperimentRunner":
        """Load a comparison from TOML and resolve scenario paths beside that file."""
        path = Path(path).resolve()
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return cls.from_config(data, directory=path.parent, revision=revision)

    @classmethod
    def from_config(cls, data: JsonObject, *, directory: Path, revision: str) -> "PairedExperimentRunner":
        """Validate scenario horizons, record file hashes and build the comparison from configuration."""
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("comparison protocol version must be 1")
        scenarios = []
        for config in data["scenarios"]:
            scenario_path = (directory / config["path"]).resolve()
            source = scenario_path.read_bytes()
            turn_limit = config["expected_turn_limit"]
            if (type(turn_limit) is not int or turn_limit <= 0
                or tomllib.loads(source.decode("utf-8"))["turn_limit"] != turn_limit):
                raise ValueError(f'{config["id"]} has a different turn limit from the comparison')
            scenarios.append(Scenario(config["id"], scenario_path, turn_limit, sha256(source).hexdigest()))

        alternative = data["alternative"]
        return cls(
            tuple(scenarios), tuple(data["seeds"]["validation"]), tuple(data["seeds"]["test"]),
            data["policy_seed"], revision,
            AssignmentPolicy.from_config(data["assignment"]),
            alternative["role"], alternative["actor_id"], alternative["agent"],
            baseline_id=data.get("baseline_id", "baseline"), alternative_id=alternative["id"],
        )

    def plan(self, split: Literal["validation", "test"]) -> tuple[tuple[RunSpec, RunSpec], ...]:
        """Enumerate scenario × seed × two variants in stable order."""
        if split not in ("test", "validation"):
            raise ValueError("evaluation split must be validation or test")
        nation, settlement = dict(self.baseline.nation), dict(self.baseline.settlement)
        changed = nation if self.changed_role == "nation" else settlement
        changed[self.changed_actor] = self.changed_agent
        alternative = AssignmentPolicy(nation, settlement, self.baseline.defaults)
        seeds = self.test_seeds if split == "test" else self.validation_seeds
        return tuple(
            (
                RunSpec(scenario, split, seed, self.policy_seed, self.revision, self.baseline_id, self.baseline),
                RunSpec(scenario, split, seed, self.policy_seed, self.revision, self.alternative_id, alternative),
            )
            for scenario in self.scenarios for seed in seeds
        )

    def compare(
        self,
        split: Literal["validation", "test"],
        run: RunEpisode,
        metrics: Sequence[MetricSelection],
    ) -> JsonObject:
        """Report baseline-minus-alternative deltas and their sample counts using complete pairs."""
        if not metrics or len({metric.key for metric in metrics}) != len(metrics):
            raise ValueError("select at least one metric with unique row keys")
        pairs = []
        counts: Counter[str] = Counter()
        differences: dict[str, MetricDeltas] = {
            scenario.scenario_id: {metric: [] for metric in metrics} for scenario in self.scenarios
        }
        for left, right in self.plan(split):
            scenario_id = left.scenario.scenario_id
            pair = self._compare_pair(left, right, run, differences[scenario_id])
            if pair["complete"]:
                counts[scenario_id] += 1
            pairs.append(pair)

        by_scenario = [
            _scenario_entry(scenario, pairs, counts[scenario.scenario_id], differences[scenario.scenario_id])
            for scenario in self.scenarios
        ]
        return {
            "split": split, "revision": self.revision, "policy_seed": self.policy_seed,
            "metric_version": METRIC_VERSION, "delta_order": [self.baseline_id, self.alternative_id],
            "changed_assignment": {
                "role": self.changed_role, "actor_id": self.changed_actor, "agent": self.changed_agent,
            },
            "expected_pairs": len(pairs), "complete_pairs": sum(counts.values()),
            "excluded_pairs": len(pairs) - sum(counts.values()),
            "complete_pair_fraction": sum(counts.values()) / len(pairs),
            "pairs": pairs, "scenarios": by_scenario,
        }

    def _compare_pair(self, left: RunSpec, right: RunSpec, run: RunEpisode, deltas: MetricDeltas) -> JsonObject:
        """Run both variants, verify their shared reset and measure the pair if both finish."""
        left_summary, left_run = _run_entry(left, run)
        right_summary, right_run = _run_entry(right, run)
        left_initial = _initial_state(left_summary)
        right_initial = _initial_state(right_summary)
        scenario_id = left.scenario.scenario_id
        if left_initial is not None and right_initial is not None and left_initial != right_initial:
            raise ValueError(f"paired reset differs for {scenario_id} seed {left.scenario_seed}")
        initial = left_initial if left_initial is not None else right_initial
        if initial is not None and not any(
            binding.role == self.changed_role and binding.entity_id == self.changed_actor
            for binding in right.assignments.resolve(initial, right.policy_seed)
        ):
            raise ValueError("the changed assignment does not refer to an actor at reset")

        complete = left_run["complete"] and right_run["complete"]
        measured = []
        if complete:
            assert left_summary is not None and right_summary is not None
            measured = _paired_metrics(_final_values(left_summary), _final_values(right_summary), deltas)
        return {
            "scenario": scenario_id, "scenario_seed": left.scenario_seed, "complete": complete,
            "runs": [left_run, right_run], "metrics": measured,
        }


def _paired_metrics(left_rows: MetricValues, right_rows: MetricValues, deltas: MetricDeltas) -> list[JsonObject]:
    """Report each final-turn delta and collect samples only where both values are known."""
    measured = []
    for metric, samples in deltas.items():
        left_value = _metric_value(left_rows, metric)
        right_value = _metric_value(right_rows, metric)
        delta = left_value - right_value if left_value is not None and right_value is not None else None
        if delta is not None:
            samples.append(delta)
        measured.append({
            **_metric_entry(metric), "baseline": left_value, "alternative": right_value, "delta": delta,
        })
    return measured


def _scenario_entry(scenario: Scenario, pairs: Sequence[JsonObject], count: int, deltas: MetricDeltas) -> JsonObject:
    """Summarize pair coverage and mean deltas over known samples for one scenario."""
    scenario_id = scenario.scenario_id
    total = sum(pair["scenario"] == scenario_id for pair in pairs)
    return {
        "scenario": scenario_id, "scenario_sha256": scenario.sha256, "turn_limit": scenario.turn_limit,
        "expected_pairs": total, "complete_pairs": count, "excluded_pairs": total - count,
        "complete_pair_fraction": count / total,
        "metrics": [
            {
                **_metric_entry(metric), "sample_pairs": len(values),
                "missing_metric_pairs": count - len(values),
                "mean_delta": mean(values) if values else None,
            }
            for metric, values in deltas.items()
        ],
    }


def _metric_entry(metric: MetricSelection) -> JsonObject:
    """Serialize a metric selector so its scope, actor and material travel with the value."""
    return {"scope": metric.scope, "actor_id": metric.actor_id, "metric": metric.metric, "material": metric.material}


def _initial_state(summary: EpisodeSummary | None) -> TurnState | None:
    """Get the episode reset state from its first opening or from the final state of a zero-turn run."""
    if summary is None:
        return None
    return summary.turns[0].intent.opening if summary.turns else summary.final_state


def _run_entry(spec: RunSpec, run: RunEpisode) -> tuple[EpisodeSummary | None, JsonObject]:
    """Run a planned variant and record its coverage, decision counts and bridge failures."""
    if sha256(spec.scenario.path.read_bytes()).hexdigest() != spec.scenario.sha256:
        raise ValueError(f"{spec.scenario.scenario_id} changed since planning")
    try:
        summary = run(spec)
    except BridgeError as error:
        return None, {
            "variant": spec.variant, "complete": False, "last_turn": None, "bridge_failures": 1,
            "reason": "bridge_startup" if isinstance(error, BridgeStartupError) else "bridge_error",
        }
    if summary is None:
        return None, {"variant": spec.variant, "complete": False, "reason": "missing_run", "last_turn": None}
    statuses = _validate_run(spec, summary)
    horizon = spec.scenario.turn_limit
    complete = summary.completed and summary.final_state.turn == horizon and len(summary.turns) == horizon
    return summary, {
        "variant": spec.variant, "complete": complete, "last_turn": summary.final_state.turn,
        "choice_statuses": dict(sorted(statuses.items())),
        "bridge_failures": int(summary.failure is not None),
        "reason": summary.failure.status if summary.failure is not None else (None if complete else "incomplete_horizon"),
    }


def _validate_run(spec: RunSpec, summary: EpisodeSummary) -> Counter[str]:
    """Count decision statuses while checking the horizon, state continuity and resolved bindings."""
    initial = _initial_state(summary)
    assert initial is not None
    expected_opening = initial
    horizon = spec.scenario.turn_limit
    if initial.turn != 0 or initial.turn_limit != horizon or summary.final_state.turn_limit != horizon:
        raise ValueError(f"{spec.variant} did not run the expected horizon from reset")
    statuses: Counter[str] = Counter()
    for turn in summary.turns:
        opening = turn.intent.opening
        if opening != expected_opening:
            raise ValueError(f"{spec.variant} has a discontinuity at turn {opening.turn}")
        if turn.intent.bindings != spec.assignments.resolve(opening, spec.policy_seed):
            raise ValueError(f"{spec.variant} used different bindings at turn {opening.turn}")
        statuses.update(choice.status for choice in turn.intent.choices)
        if turn.result is not None:
            expected_opening = turn.result.state
    if summary.final_state != expected_opening:
        raise ValueError(f"{spec.variant} final state does not match the confirmed turns")
    return statuses


def _metric_value(rows: MetricValues, metric: MetricSelection) -> float | int | None:
    """Read the selected value, treating an omitted material as zero only in a known sparse series."""
    if metric.key in rows:
        return rows[metric.key]
    series = (metric.scope, metric.actor_id, MATERIAL_SERIES_PREFIX + metric.metric, None)
    if metric.material is not None and rows.get(series) == 1:
        return 0
    return None


def _final_values(summary: EpisodeSummary) -> MetricValues:
    """Index the final turn's metric values and reject duplicate keys or rows from other turns."""
    rows = {}
    for row in summary.turns[-1].metrics:
        key = (row["scope"], row["actor_id"], row["metric"], row["material"])
        if row["turn"] != summary.final_state.turn or key in rows:
            raise ValueError("invalid or duplicate metric row at the final turn")
        rows[key] = row["value"]
    return rows
