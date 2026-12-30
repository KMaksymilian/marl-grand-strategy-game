"""Durably record a dual-role episode and publish its complete artifact."""

import base64
import csv
import hashlib
import json
import math
import os
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, fields
from pathlib import Path

from ..policies.assignment import AssignmentPolicy
from ..backends.base import BackendIdentity
from ml_brain.encoding.language_models.codec import PROMPT_VERSION
from ml_brain.connection.contracts import JsonObject, TurnResponse, TurnState, _uint
from ml_brain.connection.environment import DualRoleEnvironment, _json_line, _load_json, serialize_step_request
from ml_brain.evaluation.metrics import METRIC_COLUMNS, METRIC_VERSION
from ml_brain.connection.orchestrator import EpisodeEnvironment, StepFailure, TurnIntent

_FORMAT_VERSIONS = {"journal_version": 2, "metrics_version": METRIC_VERSION}
_ARTIFACT_FILES = ("turns.jsonl", "metrics.csv")
# The rule files required by ScenarioConfig::build in core/src/application/scenario.rs.
_RULE_FILES = (
    "resources.toml", "settlement_needs.toml", "buildings.toml", "configuration.toml",
    "units.toml", "decrees.toml", "diplomacy.toml", "settlement_happiness.toml",
)


def _sha256(data: bytes) -> str:
    """Return the SHA-256 digest of the supplied bytes as lowercase hexadecimal."""
    return hashlib.sha256(data).hexdigest()


def _result_payload(result: TurnResponse) -> JsonObject:
    """Snapshot dataclasses without recursively copying the already-JSON observations.

    The round trip turns integer actor IDs into strings before the canonical sort
    for hashing and replay. In particular "10" must sort before "2".
    """
    encoded = json.dumps(
        result, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
        default=lambda obj: {field.name: getattr(obj, field.name) for field in fields(obj)},
    )
    return _load_json(encoded.encode("utf-8"))


def _file_sha256(path: Path) -> str:
    """Hash a file as binary data and return its hexadecimal SHA-256 digest."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _scenario_inputs(path: Path) -> tuple[JsonObject, JsonObject]:
    """Load scenario settings and fingerprint the scenario and all rule files it uses."""
    data = path.read_bytes()
    config = tomllib.loads(data.decode("utf-8"))
    rules = path.parent / config["rules_directory"]
    rule_files = _RULE_FILES
    if "settlement_start" in config:
        rule_files += (config["settlement_start"],)
    return config, {
        "scenario_sha256": _sha256(data),
        "rules_sha256": {name: _file_sha256(rules / name) for name in rule_files},
    }


def _sync_directory(path: Path) -> None:
    """Flush directory metadata on platforms that support syncing an open directory."""
    if os.name == "nt":
        return  # Windows does not support fsync on an opened directory.
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_json(path: Path, payload: JsonObject, *, append: bool = False) -> None:
    """Write a JSON line, optionally append it to the existing file, and flush it to disk."""
    data = _json_line(payload)
    with path.open("ab" if append else "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _metric_row(record: JsonObject, turn: int) -> tuple:
    """Validate closing-turn metric keys and finite values before serializing in CSV column order."""
    if record.keys() != set(METRIC_COLUMNS):
        raise ValueError("unexpected metrics columns")
    row_turn, scope, actor_id, metric, material, value = (record[key] for key in METRIC_COLUMNS)
    if _uint(row_turn) != turn:
        raise ValueError("metric must use the closing turn")
    if scope not in ("nation", "settlement", "scenario", "operations"):
        raise ValueError("invalid metric scope")
    if actor_id is not None:
        _uint(actor_id, 32)
    if (scope in ("nation", "settlement") and actor_id is None) or (
        scope == "scenario" and actor_id is not None
    ):
        raise ValueError("metric actor ID does not match scope")
    if not isinstance(metric, str) or not metric:
        raise ValueError("metric must be a nonempty string")
    if material is not None and (not isinstance(material, str) or not material):
        raise ValueError("metric material must be a nonempty string or None")
    if value is not None and (
        type(value) not in (int, float) or (type(value) is float and not math.isfinite(value))
    ):
        raise ValueError("metric value must be finite numeric or None")
    return row_turn, scope, actor_id, metric, material, value


def _backend_metadata(backends: Mapping[str, BackendIdentity]) -> JsonObject:
    """Serialize each backend's public identity and generation settings for the manifest."""
    result = {}
    for key, backend in backends.items():
        # BackendIdentity settings are public generation configuration only.
        result[key] = {
            "provider": backend.provider,
            "model": backend.model,
            "revision": backend.revision,
            "settings": dict(backend.settings or {}),
        }
    return result


class EpisodeJournal:
    """One-use journal for the orchestrator's validated reset, intents and results.

    Use the same binary, scenario, seed and assignment configuration as the live
    orchestrator. Pass only public identities, generation settings and execution
    metadata.
    """

    def __init__(
        self,
        destination: Path | str,
        *,
        binary_path: Path | str,
        scenario_path: Path | str,
        revision: str,
        scenario_seed: int | None = None,
        policy_seed: int = 0,
        assignments: AssignmentPolicy | None = None,
        backends: Mapping[str, BackendIdentity] | None = None,
        expected_turn_limit: int | None = None,
        execution: JsonObject | None = None,
    ) -> None:
        """Validate journal inputs, snapshot run provenance and initialize episode bookkeeping."""
        self._destination = Path(destination).resolve()
        if self._destination.name.startswith(".staging-"):
            raise ValueError("the destination name is reserved for staging")
        self._binary = Path(binary_path).resolve()
        self._scenario = Path(scenario_path).resolve()
        scenario, inputs = _scenario_inputs(self._scenario)
        self._horizon = _uint(scenario["turn_limit"])
        if self._horizon < 1:
            raise ValueError("the episode horizon must be positive")
        if expected_turn_limit is not None and _uint(expected_turn_limit) != self._horizon:
            raise ValueError("the scenario does not have the expected turn limit")
        if not isinstance(revision, str) or not revision.strip() or type(policy_seed) is not int:
            raise ValueError("expected a code revision and integer policy seed")
        seed = _uint(scenario["seed"] if scenario_seed is None else scenario_seed)
        self._assignments = assignments if assignments is not None else AssignmentPolicy()
        self._manifest = self._build_manifest(
            inputs, seed, scenario_seed, policy_seed, revision, backends, execution,
        )
        self._artifact: Path | None = None
        self._confirmed_turn = 0
        self._pending = False
        self._ended = False
        self._metrics_turn = 0

    def _build_manifest(
        self, inputs: JsonObject, seed: int, reset_seed: int | None, policy_seed: int,
        revision: str, backends: Mapping[str, BackendIdentity] | None, execution: JsonObject | None,
    ) -> JsonObject:
        """Build a JSON snapshot of the inputs needed to identify and replay the run."""
        return _load_json(_json_line({
            **_FORMAT_VERSIONS,
            "status": "incomplete",
            "scenario": str(self._scenario),
            **inputs,
            "scenario_seed": seed,
            "reset_seed": reset_seed,
            "policy_seed": policy_seed,
            "war_seed": 0,
            "revision": revision,
            "binary_sha256": _file_sha256(self._binary),
            "horizon": self._horizon,
            "prompt_version": PROMPT_VERSION,
            "backends": _backend_metadata(backends or {}),
            **({"execution": execution} if execution is not None else {}),
            "assignments": {
                "nation": {str(actor): key for actor, key in self._assignments.nation.items()},
                "settlement": {str(actor): key for actor, key in self._assignments.settlement.items()},
                "defaults": dict(self._assignments.defaults),
            },
        }))

    def validate_run(
        self,
        environment: EpisodeEnvironment,
        assignments: AssignmentPolicy,
        policy_seed: int,
        scenario_seed: int | None,
    ) -> None:
        """Verify the provenance supplied by the live orchestrator before reset."""
        if scenario_seed != self._manifest["reset_seed"]:
            raise ValueError("the reset seed does not match the journal manifest")
        if policy_seed != self._manifest["policy_seed"]:
            raise ValueError("the policy seed does not match the journal manifest")
        if assignments != self._assignments:
            raise ValueError("the assignments do not match the journal manifest")
        if isinstance(environment, DualRoleEnvironment) and environment.source_paths != (
            self._binary, self._scenario,
        ):
            raise ValueError("the bridge binary or scenario does not match the journal manifest")

    @property
    def artifact_path(self) -> Path:
        """Return the staging or published artifact path once the journal has started."""
        if self._artifact is None:
            raise RuntimeError("the episode journal has not started")
        return self._artifact

    def _write_manifest(self, manifest: JsonObject) -> None:
        """Flush a temporary manifest before atomically replacing the current manifest."""
        temp = self.artifact_path / ".manifest.json.tmp"
        _write_json(temp, manifest)
        temp.replace(self.artifact_path / "manifest.json")
        _sync_directory(self.artifact_path)

    def start(self, opening: TurnState) -> None:
        """Validate the reset state and initialize durable artifact files in a staging directory."""
        if self._artifact is not None:
            raise RuntimeError("an episode journal can only be started once")
        if opening.turn != 0:
            raise ValueError("expected the initial bridge state")
        if opening.turn_limit != self._horizon or opening.episode_ended:
            raise ValueError("bridge reset does not match the journal horizon")
        if self._destination.exists():
            raise FileExistsError(self._destination)
        self._destination.parent.mkdir(parents=True, exist_ok=True)
        self._artifact = Path(tempfile.mkdtemp(
            prefix=f".staging-{self._destination.name}-", dir=self._destination.parent,
        ))
        self._write_manifest(self._manifest)
        self._write_metrics((METRIC_COLUMNS,), append=False)
        self._append_event({"kind": "reset", "turn": 0, "state": asdict(opening)})
        _sync_directory(self.artifact_path)
        _sync_directory(self._destination.parent)

    def _append_event(self, payload: JsonObject) -> None:
        """Append one event to the durable JSON Lines record."""
        _write_json(self.artifact_path / "turns.jsonl", payload, append=True)

    def _write_metrics(self, rows: Sequence[tuple], *, append: bool = True) -> None:
        """Write metric rows as CSV and flush them to disk before returning."""
        mode = "a" if append else "w"
        with (self.artifact_path / "metrics.csv").open(mode, encoding="utf-8", newline="") as stream:
            csv.writer(stream, lineterminator="\n").writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())

    def append_intent(self, intent: TurnIntent) -> None:
        """Record the validated open-turn request and its exact bytes before submission."""
        if self._ended or self._pending or self._confirmed_turn >= self._horizon:
            raise RuntimeError("cannot append an intent without an open turn")
        if intent.request.turn != self._confirmed_turn or intent.opening.turn != self._confirmed_turn:
            raise ValueError("intent does not match the open turn")
        if intent.request_bytes != serialize_step_request(intent.request):
            raise ValueError("intent request bytes do not match the submitted request")
        self._append_event({
            "kind": "intent",
            "turn": self._confirmed_turn,
            "bindings": [asdict(binding) for binding in intent.bindings],
            "choices": [
                {
                    "role": choice.role, "entity_id": choice.entity_id, "status": choice.status,
                    "actions": [dict(action) for action in choice.actions],
                    "queue_s": choice.queue_s,
                    **({"provider": {
                        "model": choice.model, "api_calls": choice.api_calls,
                        "input_tokens": choice.input_tokens, "output_tokens": choice.output_tokens,
                        "elapsed_s": choice.elapsed_s, "catalog_hit": choice.catalog_hit,
                        "calls": [asdict(call) for call in choice.calls],
                    }} if choice.api_calls is not None else {}),
                }
                for choice in intent.choices
            ],
            "request_b64": base64.b64encode(intent.request_bytes).decode("ascii"),
            "request_sha256": _sha256(intent.request_bytes),
        })
        self._pending = True

    def append_result(self, result: TurnResponse) -> None:
        """Record the pending request's confirmed result and advance the journal to the closing turn."""
        if self._ended or not self._pending:
            raise RuntimeError("cannot confirm a result without a pending intent")
        closing = result.state
        turn = self._confirmed_turn + 1
        if (
            closing.turn != turn
            or closing.turn_limit != self._horizon
            or closing.episode_ended != (turn == self._horizon)
        ):
            raise ValueError("result does not match the expected closing state")
        payload = _result_payload(result)
        self._append_event({
            "kind": "result", "turn": turn, "result": payload,
            "result_sha256": _sha256(_json_line(payload)[:-1]),
        })
        self._confirmed_turn = turn
        self._pending = False

    def append_metrics(self, metrics: Sequence[JsonObject]) -> None:
        """Append validated metrics once for the most recent confirmed closing turn."""
        if self._ended or self._pending or self._metrics_turn >= self._confirmed_turn:
            raise RuntimeError("metrics must follow their confirmed result")
        self._write_metrics(tuple(_metric_row(row, self._confirmed_turn) for row in metrics))
        self._metrics_turn = self._confirmed_turn

    def append_failure(self, failure: StepFailure) -> None:
        """Record the pending turn's structured failure and close the incomplete journal."""
        if self._ended or not self._pending:
            raise RuntimeError("cannot record a failure without a pending intent")
        if failure.turn != self._confirmed_turn:
            raise ValueError("failure does not match the pending intent")
        # Free-form exception messages may contain paths or provider details.
        details = {"status": failure.status, "turn": failure.turn, "code": failure.code}
        self._append_event({"kind": "failure", **details})
        self._write_manifest({**self._manifest, "failure": details})
        self._ended = True

    def finalize(self) -> None:
        """Verify inputs and publish the completed episode with checksums for both artifact files."""
        if self._ended or self._pending or self._confirmed_turn != self._horizon:
            raise RuntimeError("cannot publish before the full episode is confirmed")
        _, inputs = _scenario_inputs(self._scenario)
        for key, actual in {**inputs, "binary_sha256": _file_sha256(self._binary)}.items():
            if actual != self._manifest[key]:
                raise ValueError(f"{key} changed during the episode")
        if self._destination.exists():
            raise FileExistsError(self._destination)
        complete = {
            **self._manifest,
            "status": "complete",
            "checksums": {name: _file_sha256(self.artifact_path / name) for name in _ARTIFACT_FILES},
        }
        self._write_manifest(complete)
        try:
            self.artifact_path.rename(self._destination)
        except OSError:
            self._write_manifest(self._manifest)
            raise
        self._artifact = self._destination
        self._ended = True
        _sync_directory(self._destination.parent)
