"""Verify an episode from recorded requests on a fresh Rust bridge."""

import base64
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from ml_brain.connection.contracts import (
    DECISION_CONTRACT_VERSION, SUPPORTED_DECISION_CONTRACT_VERSIONS, JsonObject, _object, _uint,
)
from ml_brain.connection.environment import BridgeError, BridgeStartupError, DualRoleEnvironment, _decode_request, _json_line, _load_json
from ml_brain.evaluation.journal import _ARTIFACT_FILES, _FORMAT_VERSIONS, _file_sha256, _scenario_inputs, _sha256

ReplayMode = Literal["full", "confirmed-prefix"]


class ReplayMismatch(ValueError):
    """The recorded artifact or the reproduced Rust result did not match."""


@dataclass(frozen=True)
class ReplayReport:
    mode: ReplayMode
    completed: bool
    confirmed_turns: int
    last_confirmed_turn: int
    pending_turn: int | None
    failure: JsonObject | None


def _compare(expected: object, actual: object, location: str) -> None:
    """Compare nested JSON values recursively and report the first differing field or array entry."""
    if type(expected) is type(actual):
        if isinstance(expected, dict):
            for key in sorted(expected.keys() | actual.keys()):
                if key not in expected or key not in actual:
                    raise ReplayMismatch(f"{location}.{key}: field is missing")
                _compare(expected[key], actual[key], f"{location}.{key}")
            return
        if isinstance(expected, list):
            if len(expected) != len(actual):
                raise ReplayMismatch(f"{location}: array length differs")
            for index, (left, right) in enumerate(zip(expected, actual)):
                _compare(left, right, f"{location}[{index}]")
            return
        if repr(expected) == repr(actual):
            return
    raise ReplayMismatch(f"{location}: value differs")


def _records(path: Path, *, partial: bool) -> Iterator[JsonObject]:
    """Yield parsed event lines and tolerate a final unfinished write only in a partial artifact."""
    with path.open("rb") as stream:
        for index, line in enumerate(stream, start=1):
            if not line.endswith(b"\n"):
                if partial:
                    return  # A process can die before finishing its final write.
                raise ReplayMismatch(f"turns.jsonl line {index}: truncated record")
            try:
                yield _load_json(line)
            except ValueError as error:
                raise ReplayMismatch(f"turns.jsonl line {index}: invalid record") from error


def _record_data(record: JsonObject, key: str, turn: int) -> JsonObject:
    """Read an object field and pinpoint the replay turn if the field is missing or invalid."""
    try:
        return _object(record[key])
    except (ValueError, KeyError) as error:
        raise ReplayMismatch(f"turn {turn}.{key}: missing or invalid record") from error


def _opening_state(reset: JsonObject | None) -> tuple[JsonObject, int, int | None]:
    """Recover the recorded opening and optional reset configuration."""
    if reset is None or reset.get("kind") != "reset":
        raise ReplayMismatch("turn 0: missing reset record")
    _require_turn(reset, 0)
    state = _record_data(reset, "state", 0)
    contract = state.get("decision_contract")
    if contract is None:
        return state, DECISION_CONTRACT_VERSION, None
    try:
        contract = _object(contract)
        version = _uint(contract["version"], 32)
        if version not in SUPPORTED_DECISION_CONTRACT_VERSIONS:
            raise ValueError("unsupported decision contract version")
        return state, version, _uint(contract["command_limit"], 32)
    except (ValueError, KeyError) as error:
        raise ReplayMismatch(f"turn 0.state.decision_contract: {error}") from error


def _match_legacy_state(expected: JsonObject, actual: JsonObject) -> None:
    """Allow older journals to omit the absent opt-in field."""
    if "decision_contract" not in expected and actual.get("decision_contract") is None:
        actual.pop("decision_contract", None)


def _require_turn(record: JsonObject, turn: int) -> None:
    """Reject records whose integer turn number differs from the expected replay turn."""
    if type(record.get("turn")) is not int or record["turn"] != turn:
        raise ReplayMismatch(f"turn {turn}: out-of-order {record.get('kind')} record")


def _request_bytes(record: JsonObject, turn: int) -> bytes:
    """Recover the original request bytes and verify their checksum and opening turn."""
    try:
        payload = base64.b64decode(record["request_b64"], validate=True)
        request = _decode_request(payload)
    except (ValueError, KeyError, TypeError) as error:
        raise ReplayMismatch(f"turn {turn}.request_b64: invalid request bytes") from error
    if _sha256(payload) != record.get("request_sha256"):
        raise ReplayMismatch(f"turn {turn}.request_sha256: request bytes differ")
    if request.turn != turn:
        raise ReplayMismatch(f"turn {turn}.request.turn: value differs")
    return payload


class EpisodeReplay:
    """Compare the recorded reset and each confirmed step without creating agents."""

    def __init__(
        self,
        artifact_path: Path | str,
        *,
        binary_path: Path | str,
        scenario_path: Path | str | None = None,
        timeout_s: float = 30,
    ) -> None:
        """Resolve the replay paths and store the timeout for Rust bridge calls."""
        self._artifact = Path(artifact_path).resolve()
        self._binary = Path(binary_path).resolve()
        self._scenario = None if scenario_path is None else Path(scenario_path).resolve()
        self._timeout_s = timeout_s

    def _manifest(self) -> JsonObject:
        """Load the artifact manifest and verify the supported format versions, war seed and status."""
        try:
            manifest = _load_json((self._artifact / "manifest.json").read_bytes())
        except (OSError, ValueError) as error:
            raise ReplayMismatch("manifest.json: cannot read the episode manifest") from error
        for key, version in _FORMAT_VERSIONS.items():
            _compare(version, manifest.get(key), f"manifest.{key}")
        _compare(0, manifest.get("war_seed"), "manifest.war_seed")
        if manifest.get("status") not in ("complete", "incomplete"):
            raise ReplayMismatch("manifest.status: unknown status")
        return manifest

    def _verify_inputs(self, manifest: JsonObject, scenario: Path) -> None:
        """Verify the binary and rule fingerprints, effective seed and scenario horizon against the manifest."""
        try:
            _compare(manifest.get("binary_sha256"), _file_sha256(self._binary), "manifest.binary_sha256")
            config, inputs = _scenario_inputs(scenario)
            for key, value in inputs.items():
                _compare(manifest.get(key), value, f"manifest.{key}")
            reset_seed = manifest["reset_seed"]
            effective_seed = _uint(config["seed"] if reset_seed is None else reset_seed)
            _compare(manifest.get("scenario_seed"), effective_seed, "manifest.scenario_seed")
            _compare(manifest.get("horizon"), _uint(config["turn_limit"]), "manifest.horizon")
        except ReplayMismatch:
            raise
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ReplayMismatch(f"manifest inputs: {error}") from error

    def _verify_checksums(self, manifest: JsonObject) -> None:
        """Check the published JSON Lines and CSV files against their manifest checksums."""
        try:
            for name in _ARTIFACT_FILES:
                expected = _object(manifest.get("checksums")).get(name)
                _compare(expected, _file_sha256(self._artifact / name), f"manifest.checksums.{name}")
        except ReplayMismatch:
            raise
        except (OSError, ValueError) as error:
            raise ReplayMismatch(f"manifest.checksums: {error}") from error

    def run(self, mode: ReplayMode = "full") -> ReplayReport:
        """Validate the artifact and replay the recorded requests on a fresh Rust bridge."""
        if mode not in ("full", "confirmed-prefix"):
            raise ValueError("use full or confirmed-prefix replay")
        manifest = self._manifest()
        complete = manifest["status"] == "complete" and not self._artifact.name.startswith(".staging-")
        if mode == "full" and not complete:
            raise ReplayMismatch("manifest.status: full replay requires a published episode")
        try:
            scenario = self._scenario if self._scenario is not None else Path(manifest["scenario"])
        except (KeyError, TypeError) as error:
            raise ReplayMismatch("manifest.scenario: missing scenario path") from error
        self._verify_inputs(manifest, scenario)
        try:
            records = _records(self._artifact / "turns.jsonl", partial=not complete)
            opening, version, command_limit = _opening_state(next(records, None))
            with DualRoleEnvironment(
                self._binary, scenario, timeout_s=self._timeout_s, command_limit=command_limit,
                decision_contract_version=version,
            ) as bridge:
                self._reset(bridge, opening, manifest)
                report = self._replay(bridge, manifest, mode, complete, records)
        except (BridgeStartupError, OSError) as error:
            raise ReplayMismatch(f"cannot read the episode or start Rust: {error}") from error
        if complete:
            self._verify_checksums(manifest)
        return report

    def _replay(
        self, bridge: DualRoleEnvironment, manifest: JsonObject, mode: ReplayMode, complete: bool,
        records: Iterator[JsonObject],
    ) -> ReplayReport:
        """Sequentially replay confirmed turns until the recorded episode ends."""
        horizon = manifest["horizon"]

        confirmed = 0
        pending = None
        failure = None
        for record in records:
            kind = record.get("kind")
            if failure is not None or confirmed >= horizon:
                raise ReplayMismatch(f"turn {confirmed}: unexpected record after the episode ended")
            if kind == "intent" and pending is None:
                _require_turn(record, confirmed)
                pending = _request_bytes(record, confirmed)
            elif kind == "result" and pending is not None:
                self._confirm(bridge, record, pending, confirmed + 1)
                confirmed += 1
                pending = None
            elif kind == "failure" and pending is not None:
                _require_turn(record, confirmed)
                if record.get("status") not in ("step_rejected", "step_unknown"):
                    raise ReplayMismatch(f"turn {confirmed}.failure.status: unknown status")
                failure = {key: record.get(key) for key in ("status", "turn", "code")}
            else:
                raise ReplayMismatch(f"turn {confirmed}: unexpected {kind} record")

        if manifest.get("failure") is not None:
            _compare(manifest["failure"], failure, "manifest.failure")
        if complete and (confirmed != horizon or pending is not None):
            raise ReplayMismatch(f"turn {confirmed}: published episode does not cover its horizon")
        return ReplayReport(
            mode, complete, confirmed, confirmed, confirmed if pending is not None else None, failure,
        )

    @staticmethod
    def _reset(bridge: DualRoleEnvironment, opening: JsonObject, manifest: JsonObject) -> None:
        """Reset the bridge with the recorded seed and compare its opening state with the reset event."""
        try:
            state = bridge.reset(seed=manifest["reset_seed"])
        except (BridgeError, TimeoutError) as error:
            raise ReplayMismatch(f"turn 0.reset: {error}") from error
        actual = _load_json(_json_line(asdict(state)))
        _match_legacy_state(opening, actual)
        _compare(opening, actual, "turn 0.state")

    @staticmethod
    def _confirm(
        bridge: DualRoleEnvironment, record: JsonObject, payload: bytes, turn: int,
    ) -> None:
        """Verify the result checksum, execute the recorded request and compare the reproduced result."""
        _require_turn(record, turn)
        expected = _record_data(record, "result", turn)
        if _sha256(_json_line(expected)[:-1]) != record.get("result_sha256"):
            raise ReplayMismatch(f"turn {turn}.result_sha256: recorded result differs")
        try:
            result = bridge.step_serialized(payload)
        except BridgeError as error:
            raise ReplayMismatch(f"turn {turn}.request: {error}") from error
        actual = _load_json(_json_line(asdict(result)))
        if isinstance(expected.get("state"), dict):
            _match_legacy_state(expected["state"], actual["state"])
        _compare(expected, actual, f"turn {turn}.result")
