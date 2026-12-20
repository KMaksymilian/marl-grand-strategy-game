"""Run, compare, and replay dual-role experiments through the Rust bridge."""

import argparse
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from math import isfinite
import json
from pathlib import Path
import re
import sys
import tomllib

from .policies.agents import NationModelAgent, SettlementModelAgent
from .policies.assignment import AssignmentPolicy
from .contracts import (
    DECISION_CONTRACT_VERSION, DEFAULT_COMMAND_LIMIT, SUPPORTED_DECISION_CONTRACT_VERSIONS,
    JsonObject, _uint,
)
from .environment import BridgeError, DualRoleEnvironment
from .episodes.evaluation import MetricSelection, PairedExperimentRunner
from .episodes.journal import EpisodeJournal
from .episodes.metrics import TurnEvaluator
from .orchestrator import EpisodeOrchestrator
from .policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from .episodes.replay import EpisodeReplay


_ROLES = ("nation", "settlement")
_AGENT_TYPES = {
    "reference_nation": ("nation", ReferenceNationAgent),
    "reference_settlement": ("settlement", ReferenceSettlementAgent),
}
_MODEL_AGENTS = {"nation": NationModelAgent, "settlement": SettlementModelAgent}
_BACKEND_OPTIONS = {
    "falcon": {"device", "dtype", "max_new_tokens", "local_files_only"},
    "openai": {"model", "max_output_tokens"},
    "jev": {"space", "model", "strategy", "bins", "max_connections", "max_requests", "compact", "keep_alive"},
}


class _AbstainAgent:
    def decide(self, observation, context):
        """Return an abstention for every observation assigned to the no-action agent."""
        return {"kind": "abstain"}


def _table(value, name):
    """Require a TOML table and identify the offending setting if its value has another type."""
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a TOML table")
    return value


def _options(value, allowed, name):
    """Validate a TOML table and reject keys outside the allowed set."""
    table = _table(value, name)
    unknown = table.keys() - allowed
    if unknown:
        raise ValueError(f"{name} has unknown fields: {', '.join(sorted(unknown))}")
    return table


def _timeout(value, name):
    """Validate a finite positive timeout expressed in seconds."""
    if type(value) not in (int, float) or not isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be positive finite seconds")
    return value


def _label(value, name):
    """Validate an artifact directory label and reject reserved Windows device names."""
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
        raise ValueError(f"{name} must use letters, digits, underscores or hyphens")
    # Windows resolves reserved device names even when used as directory names.
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", value.upper()):
        raise ValueError(f"{name} is reserved")
    return value


def _build_backend(config):
    """Construct the configured model provider with its validated backend options."""
    options = {key: value for key, value in config.items() if key != "kind"}
    if config["kind"] == "falcon":
        from .backends.falcon import FalconBackend

        return FalconBackend(**options)
    if config["kind"] == "jev":
        from .backends.jev import JevBackend

        if "space" in options:
            from .policies.space import PolicySpace

            config = _options(options["space"], set(PolicySpace.__dataclass_fields__), "space")
            if config.get("version") != "discrete-v1":
                raise ValueError("specify space.version = 'discrete-v1'")
            # TOML has no null literal.
            if config.get("top_k") == "all":
                config = dict(config, top_k=None)
            options["space"] = PolicySpace(**config)
        return JevBackend(**options)
    from .backends.openai import OpenAIBackend

    return OpenAIBackend(**options)


def _validate_backends(config):
    """Validate provider kinds and options and return the configured backends by key."""
    backends = _table(config, "backends")
    for key, spec in backends.items():
        name = f"backends.{key}"
        kind = _table(spec, name).get("kind")
        if kind not in _BACKEND_OPTIONS:
            raise ValueError(f"{name} must select one of: {', '.join(_BACKEND_OPTIONS)}")
        _options(spec, _BACKEND_OPTIONS[kind] | {"kind"}, name)
        if kind == "openai" and "model" not in spec:
            raise ValueError(f"{name}.model is required")
        if kind == "falcon" and type(spec.get("local_files_only", True)) is not bool:
            raise ValueError(f"{name}.local_files_only must be a boolean")
    return backends


@dataclass(frozen=True)
class _Runtime:
    actor_timeout_s: float
    turn_decision_timeout_s: float
    bridge_timeout_s: float
    actor_workers: int
    agents: dict
    roles: dict
    backends: dict
    command_limit: int | None
    decision_contract_version: int

    @classmethod
    def from_config(cls, config):
        """Validate the version, timeouts, providers, and agent roles for one experiment runtime."""
        if type(config["version"]) is not int or config["version"] != 1:
            raise ValueError("configuration version must be 1")
        timeouts = {
            key: _timeout(config[key], key)
            for key in ("actor_timeout_s", "turn_decision_timeout_s", "bridge_timeout_s")
        }
        backends = _validate_backends(config.get("backends", {}))
        command_limit = None
        decision_contract_version = DECISION_CONTRACT_VERSION
        if "decision_contract" in config:
            decision = _options(config["decision_contract"], {"version", "command_limit"}, "decision_contract")
            decision_contract_version = decision.get("version", DECISION_CONTRACT_VERSION)
            if (
                type(decision_contract_version) is not int
                or decision_contract_version not in SUPPORTED_DECISION_CONTRACT_VERSIONS
            ):
                raise ValueError("unsupported decision_contract.version")
            try:
                command_limit = _uint(decision.get("command_limit", DEFAULT_COMMAND_LIMIT), 32)
            except ValueError as error:
                raise ValueError("decision_contract.command_limit must be an unsigned 32-bit integer") from error
        agents = _table(config["agents"], "agents")
        roles = {}
        for key, spec in agents.items():
            name = f"agents.{key}"
            kind = _table(spec, name).get("kind")
            if kind in _AGENT_TYPES:
                _options(spec, {"kind"}, name)
                roles[key] = _AGENT_TYPES[kind][0]
                continue
            if kind not in ("abstain", "model"):
                raise ValueError(f"{name} has an unknown agent kind")
            options = {"kind", "role", "backend"} if kind == "model" else {"kind", "role"}
            _options(spec, options, name)
            role = spec.get("role")
            if role not in _ROLES:
                raise ValueError(f"{name}.role must select nation or settlement")
            if kind == "model" and spec.get("backend") not in backends:
                raise ValueError(f"{name} must select a configured backend")
            roles[key] = role
        workers = config.get("actor_workers", 1)
        if type(workers) is not int or not 1 <= workers <= 64:
            raise ValueError("actor_workers must be between 1 and 64")
        return cls(
            actor_workers=workers, **timeouts, agents=agents, roles=roles, backends=backends,
            command_limit=command_limit, decision_contract_version=decision_contract_version,
        )

    def validate(self, assignments):
        """Check that every assignment points to an agent configured for the correct role."""
        assignments.validate(
            {key for key, role in self.roles.items() if role == "nation"},
            {key for key, role in self.roles.items() if role == "settlement"},
        )
        if self.command_limit is not None and self.decision_contract_version == DECISION_CONTRACT_VERSION:
            return
        if any(
            agent["kind"] == "model" and self.backends[agent["backend"]]["kind"] == "jev"
            for agent in self.selected_agents(assignments).values()
        ):
            raise ValueError(f"Jev requires a [decision_contract] table with version = {DECISION_CONTRACT_VERSION}")

    def selected_agents(self, assignments):
        """Return the role-resolved specifications for all agents referenced by the assignments."""
        agent_keys = set(assignments.nation.values()) | set(assignments.settlement.values())
        agent_keys.update(assignments.defaults.values())
        return {
            key: {**self.agents[key], "role": self.roles[key]}
            for key in sorted(agent_keys)
        }

    def build_backends(self, agents, cleanup):
        """Create one backend per selected provider key and register each instance for cleanup."""
        backends = {}
        for key in sorted({spec["backend"] for spec in agents.values() if spec["kind"] == "model"}):
            backend = _build_backend(self.backends[key])
            cleanup.callback(backend.close)
            backends[key] = backend
        return backends

    def build_agents(self, agents, backends):
        """Create the selected agents and index them by role and assignment key."""
        registries = {role: {} for role in _ROLES}
        for key, spec in agents.items():
            kind, role = spec["kind"], spec["role"]
            if kind == "model":
                agent = _MODEL_AGENTS[role](backends[spec["backend"]])
            elif kind == "abstain":
                agent = _AbstainAgent()
            else:
                agent = _AGENT_TYPES[kind][1]()
            registries[role][key] = agent
        return registries


def _episode(runtime, bridge, destination, scenario, horizon, seed, policy_seed, assignments, revision, variant):
    """Run one seeded episode with its configured agents and return the summary and journal path."""
    if destination.exists():
        raise FileExistsError(f"Output directory already exists: {destination}")
    agents = runtime.selected_agents(assignments)
    execution = {
        "variant": variant, "agents": agents,
        **({"actor_workers": runtime.actor_workers} if runtime.actor_workers != 1 else {}),
        "actor_timeout_s": runtime.actor_timeout_s,
        "turn_decision_timeout_s": runtime.turn_decision_timeout_s,
        "bridge_timeout_s": runtime.bridge_timeout_s,
    }
    if runtime.command_limit is not None:
        execution["decision_contract"] = {
            "version": runtime.decision_contract_version, "command_limit": runtime.command_limit,
        }
    with ExitStack() as cleanup:
        backends = runtime.build_backends(agents, cleanup)
        registries = runtime.build_agents(agents, backends)
        journal = EpisodeJournal(
            destination, binary_path=bridge, scenario_path=scenario, revision=revision,
            scenario_seed=seed, policy_seed=policy_seed, assignments=assignments,
            expected_turn_limit=horizon,
            backends={key: backend.identity() for key, backend in backends.items()},
            execution=execution,
        )
        environment = cleanup.enter_context(
            DualRoleEnvironment(
                bridge, scenario, timeout_s=runtime.bridge_timeout_s, command_limit=runtime.command_limit,
                decision_contract_version=runtime.decision_contract_version,
            )
        )
        summary = EpisodeOrchestrator(
            environment, assignments, nation_agents=registries["nation"],
            settlement_agents=registries["settlement"], policy_seed=policy_seed,
            actor_workers=runtime.actor_workers,
            actor_timeout_s=runtime.actor_timeout_s,
            turn_decision_timeout_s=runtime.turn_decision_timeout_s,
            evaluator=TurnEvaluator(), journal=journal,
        ).run_episode(seed)
        return summary, str(journal.artifact_path)


def _run(args, config, runtime):
    """Validate a single-run configuration and return the episode status and artifact location."""
    _options(config, {
        "version", "scenario", "scenario_seed", "policy_seed", "expected_turn_limit", "variant",
        "actor_timeout_s", "turn_decision_timeout_s", "bridge_timeout_s", "actor_workers", "agents", "backends", "assignment",
        "decision_contract",
    }, "run configuration")
    scenario = Path(config["scenario"])
    seed, policy_seed = config["scenario_seed"], config["policy_seed"]
    if type(seed) is not int or not 0 <= seed < 2**64 or type(policy_seed) is not int:
        raise ValueError("run requires an unsigned 64-bit scenario seed and an integer policy seed")
    horizon = config["expected_turn_limit"]
    if type(horizon) is not int or horizon <= 0:
        raise ValueError("expected_turn_limit must be a positive integer")
    variant = _label(config.get("variant", "baseline"), "variant ID")
    assignments = AssignmentPolicy.from_config(config["assignment"])
    runtime.validate(assignments)
    summary, artifact = _episode(
        runtime, args.bridge, args.output, scenario, horizon, seed, policy_seed, assignments, args.revision, variant,
    )
    return {
        "variant": variant, "complete": summary.completed, "last_turn": summary.final_state.turn,
        "reason": summary.failure.status if summary.failure else None, "artifact_path": artifact,
    }, 0 if summary.completed else 1


def _metric_selections(config):
    """Validate unique metric selections and their scope, actor ID, and material filters."""
    entries = config["metrics"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("compare requires at least one [[metrics]] entry")
    metrics = []
    for entry in entries:
        _options(entry, {"metric", "scope", "actor_id", "material"}, "metrics entry")
        selection = MetricSelection(**entry)
        if not isinstance(selection.metric, str) or not selection.metric:
            raise ValueError("metric must be a nonempty string")
        if selection.scope not in ("scenario", "operations", *_ROLES):
            raise ValueError("metric scope must be scenario, operations, nation or settlement")
        actor = selection.actor_id
        if selection.scope in _ROLES:
            if type(actor) is not int or not 0 <= actor < 2**32:
                raise ValueError("role-scoped metrics require an unsigned 32-bit actor_id")
        elif actor is not None:
            raise ValueError("scenario and operations metrics cannot specify actor_id")
        if selection.material is not None and not isinstance(selection.material, str):
            raise ValueError("metric material must be a string")
        metrics.append(selection)
    if len({metric.key for metric in metrics}) != len(metrics):
        raise ValueError("metric selections must be unique")
    return metrics


def _compare(args, config, runtime):
    """Compare paired runs and write the report with each run linked to its journal artifact."""
    _options(config, {
        "version", "policy_seed", "baseline_id", "seeds", "scenarios", "alternative", "metrics",
        "actor_timeout_s", "turn_decision_timeout_s", "bridge_timeout_s", "actor_workers", "agents", "backends", "assignment",
        "decision_contract",
    }, "compare configuration")
    experiment = PairedExperimentRunner.from_config(config, directory=args.config.resolve().parent, revision=args.revision)
    metrics = _metric_selections(config)
    _validate_comparison(experiment, args.split, runtime)
    args.output.mkdir(parents=True, exist_ok=False)
    artifacts = {}

    def run(spec):
        """Execute a planned run and record its journal path by scenario, seed, and variant."""
        key = (spec.scenario.scenario_id, spec.scenario_seed, spec.variant)
        destination = args.output / key[0] / str(key[1]) / key[2]
        summary, artifacts[key] = _episode(
            runtime, args.bridge, destination, spec.scenario.path, spec.scenario.turn_limit,
            spec.scenario_seed, spec.policy_seed, spec.assignments, spec.revision, spec.variant,
        )
        return summary

    report = experiment.compare(args.split, run, metrics)
    for pair in report["pairs"]:
        for run_entry in pair["runs"]:
            key = (pair["scenario"], pair["scenario_seed"], run_entry["variant"])
            run_entry["artifact_path"] = artifacts.get(key)
    report_path = args.output / "comparison.json"
    temporary = report_path.with_suffix(".json.tmp")
    temporary.write_text(_json(report) + "\n", encoding="utf-8")
    temporary.replace(report_path)
    return report, 1 if report["excluded_pairs"] else 0


def _validate_comparison(experiment, split, runtime):
    """Validate labels, assignments, and provider settings before creating comparison artifacts."""
    scenario_ids = [_label(scenario.scenario_id, "scenario ID") for scenario in experiment.scenarios]
    variants = [_label(variant, "variant ID") for variant in (experiment.baseline_id, experiment.alternative_id)]
    if len({key.lower() for key in scenario_ids}) != len(scenario_ids) or variants[0].lower() == variants[1].lower():
        raise ValueError("scenario and variant IDs must be distinct regardless of case")
    agents = {}
    for spec in experiment.plan(split)[0]:
        runtime.validate(spec.assignments)
        agents.update(runtime.selected_agents(spec.assignments))
    # Constructors validate the settings without starting a worker or sending requests.
    with ExitStack() as cleanup:
        runtime.build_backends(agents, cleanup)


def _json(report: JsonObject) -> str:
    """Serialize a report as indented JSON with finite numeric values."""
    return json.dumps(report, indent=2, allow_nan=False)


def _parser():
    """Define the arguments for the run, compare, and replay subcommands."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("train", "evaluate"):
        command = commands.add_parser(name)
        command.add_argument("--bridge", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--workers", type=int, default=1)
        command.add_argument("--scenario", help="scenario path relative to repository or absolute")
        command.add_argument("--horizon", type=int)
        command.add_argument("--nations", type=int)
        command.add_argument("--settlements", type=int)
        command.add_argument("--profile", choices=("faction-v2", "faction-economy-v1"))
        command.add_argument("--candidate-limit", type=int)
        if name == "train":
            command.add_argument("--episodes", type=int, default=1)
            command.add_argument("--resume", type=Path)
            command.add_argument("--self-play", action="store_true", default=None)
            command.add_argument("--seed", type=int)
            command.add_argument("--bounded", action="store_true", default=None)
            command.add_argument("--mode", choices=("balanced", "gold", "sum", "geometric"))
            command.add_argument("--train-maps", type=int, nargs="+")
            command.add_argument("--vary-world-seed", action="store_true", default=None)
            command.add_argument("--world-seed", type=int, dest="train_world_seed")
            command.add_argument("--vigilance", type=float, nargs=3)
            command.add_argument("--q-init", type=float)
            command.add_argument("--epsilon-start", type=float)
            command.add_argument("--epsilon-end", type=float)
            command.add_argument("--decay", type=int)
            command.add_argument("--no-updates", dest="updates", action="store_false", default=None)
        else:
            command.add_argument("--checkpoint", type=Path)
            command.add_argument("--seat", type=int, default=0)
            command.add_argument("--baseline", choices=("random", "reference", "pass", "economy"), default="random")
            command.add_argument("--map-seed", type=int)
            command.add_argument("--world-seed", type=int, default=2026)
            command.add_argument("--seed", type=int)
    export = commands.add_parser("export-evaluation")
    export.add_argument("--bridge", type=Path, required=True)
    export.add_argument("--checkpoint", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    for name in ("run", "compare"):
        command = commands.add_parser(name)
        command.add_argument("config", type=Path)
        command.add_argument("--bridge", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--revision", required=True, help="source revision recorded in artifacts")
        if name == "compare":
            command.add_argument("--split", choices=("validation", "test"), required=True)
    replay = commands.add_parser("replay")
    replay.add_argument("artifact", type=Path)
    replay.add_argument("--bridge", type=Path, required=True)
    replay.add_argument("--mode", choices=("full", "confirmed-prefix"), default="full")
    replay.add_argument("--scenario", type=Path, help="relocated scenario with matching input hashes")
    replay.add_argument("--bridge-timeout-s", type=float, default=30)
    return parser


def main(argv=None, *, configure_run=None):
    """Dispatch the requested experiment command and print its report or an error for that command."""
    args = _parser().parse_args(argv)
    try:
        if args.command in ("train", "evaluate"):
            from .episodes.training import execute_td
            payload, status = execute_td(args), 0
        elif args.command == "export-evaluation":
            from .episodes.training import export_evaluation
            payload, status = export_evaluation(args.checkpoint, args.bridge, args.output), 0
        elif args.command == "replay":
            report = EpisodeReplay(
                args.artifact, binary_path=args.bridge, scenario_path=args.scenario,
                timeout_s=_timeout(args.bridge_timeout_s, "bridge timeout"),
            ).run(args.mode)
            payload, status = asdict(report), 0
        else:
            if not args.revision.strip():
                raise ValueError("--revision must identify the source revision")
            if not args.bridge.is_file():
                raise FileNotFoundError(args.bridge)
            config = tomllib.loads(args.config.read_text(encoding="utf-8"))
            if args.command == "run" and configure_run is not None:
                configure_run(config)
            runtime = _Runtime.from_config(config)
            execute = _run if args.command == "run" else _compare
            payload, status = execute(args, config, runtime)
    except (BridgeError, OSError, ValueError, TypeError, KeyError) as error:
        print(f"brains {args.command}: {error}", file=sys.stderr)
        return 2
    print(_json(payload))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
