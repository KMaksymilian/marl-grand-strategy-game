"""Run one turn at a time over the Rust bridge's JSONL subprocess."""

import json
import math
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic
from typing import Any

from ml_brain.connection.contracts import (
    DECISION_CONTRACT_VERSION,
    SUPPORTED_DECISION_CONTRACT_VERSIONS,
    JsonObject,
    NationDecision,
    SettlementDecision,
    TurnRequest,
    TurnResponse,
    TurnState,
    _OpeningState,
    _array,
    _decode_state,
    _decode_step,
    _object,
    _uint,
)

_REJECTION_CODES = frozenset({
    "invalid_request", "wrong_session", "stale_turn",
    "episode_ended", "invalid_batch", "preflight_failed",
})


class BridgeError(RuntimeError):
    """Communication with the Rust simulation failed."""


class StepRejected(BridgeError):
    """The bridge confirmed rejection before changing the world."""

    def __init__(self, code: str, message: str, turn: int | None):
        """Store the bridge rejection code, message, and turn alongside the exception text."""
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.turn = turn


class StepOutcomeUnknown(BridgeError):
    """The bridge did not confirm the step. The session has been closed."""


class BridgeStartupError(BridgeError):
    """The Rust process could not be started."""


def _json_line(value: JsonObject) -> bytes:
    """Encode a JSON object as a canonical UTF-8 line for the Rust bridge."""
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8") + b"\n"


def _unique_keys(pairs: list[tuple[str, Any]]) -> JsonObject:
    """Build a JSON object and reject duplicate keys during decoding."""
    result: JsonObject = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _finite_float(value: str) -> float:
    """Parse a JSON number as a float and reject nonfinite values."""
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("nonfinite JSON number")
    return parsed


def _load_json(payload: bytes) -> JsonObject:
    """Decode a UTF-8 JSON object with unique keys and finite numbers."""
    return _object(json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=_unique_keys,
        parse_float=_finite_float,
        parse_constant=_finite_float,
    ))


def _decision_payload(
    decisions: Sequence[NationDecision] | Sequence[SettlementDecision],
    actor_key: str,
) -> list[JsonObject]:
    """Convert role-specific decisions to JSON objects with actor IDs and action lists."""
    return [
        {actor_key: getattr(decision, actor_key), "actions": [dict(action) for action in decision.actions]}
        for decision in decisions
    ]


def serialize_step_request(request: TurnRequest) -> bytes:
    """Return canonical UTF-8 bytes for both live submission and the journal."""
    return _json_line({
        "op": "step",
        "request": {
            "turn": request.turn,
            "nation_decisions": _decision_payload(request.nation_decisions, "nation_id"),
            "settlement_decisions": _decision_payload(request.settlement_decisions, "settlement_id"),
        },
    })


def _decode_request(payload: bytes) -> TurnRequest:
    """Validate one serialized step envelope and reconstruct the decisions for both roles."""
    if not isinstance(payload, bytes) or not payload.endswith(b"\n") or payload.count(b"\n") != 1:
        raise ValueError("expected exactly one UTF-8 JSONL request")
    envelope = _load_json(payload)
    if envelope.keys() != {"op", "request"} or envelope["op"] != "step":
        raise ValueError("expected a step envelope")
    request = _object(envelope["request"])
    if request.keys() != {"turn", "nation_decisions", "settlement_decisions"}:
        raise ValueError("unexpected step request fields")

    def decisions(role: str) -> list[tuple[int, list[JsonObject]]]:
        """Read one role's decision entries and validate each actor ID and action list."""
        actor_key = f"{role}_id"
        rows = []
        for value in _array(request[f"{role}_decisions"]):
            decision = _object(value)
            if decision.keys() != {actor_key, "actions"}:
                raise ValueError(f"unexpected {role} decision fields")
            actor_id = _uint(decision[actor_key], 32)
            actions = [_object(action) for action in _array(decision["actions"])]
            rows.append((actor_id, actions))
        return rows

    return TurnRequest(
        _uint(request["turn"]),
        tuple(NationDecision(actor_id, actions) for actor_id, actions in decisions("nation")),
        tuple(SettlementDecision(actor_id, actions) for actor_id, actions in decisions("settlement")),
    )


def _result_or_rejection(envelope: JsonObject, expected_turn: int | None) -> JsonObject:
    """Return a successful bridge result or raise a confirmed rejection for the expected turn."""
    if envelope.keys() == {"ok", "result"} and envelope["ok"] is True:
        return _object(envelope["result"])
    if envelope.keys() == {"ok", "error"} and envelope["ok"] is False:
        error = _object(envelope["error"])
        code = error["code"]
        message = error["message"]
        turn = error["turn"]
        if turn is not None:
            _uint(turn)
        if (
            error.keys() == {"code", "message", "turn"}
            and isinstance(code, str)
            and code in _REJECTION_CODES
            and isinstance(message, str)
            and turn == expected_turn
        ):
            raise StepRejected(code, message, turn)
    raise ValueError("unexpected JSONL response envelope")


class DualRoleEnvironment:
    """Own a single Rust subprocess with a deadline for each JSONL exchange."""

    def __init__(
        self,
        binary_path: str | Path,
        scenario_path: str | Path,
        *,
        timeout_s: float = 30,
        command_limit: int | None = None,
        decision_contract_version: int = DECISION_CONTRACT_VERSION,
        economic_context: bool = False,
    ) -> None:
        """Start the Rust bridge for the scenario and initialize serialized access to the session."""
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("bridge timeout must be finite and positive")
        self._economic_context = economic_context
        self._command_limit = None if command_limit is None else _uint(command_limit, 32)
        if _uint(decision_contract_version, 32) not in SUPPORTED_DECISION_CONTRACT_VERSIONS:
            raise ValueError("unsupported decision contract version")
        self._decision_contract_version = decision_contract_version if command_limit is not None else None
        self._source_paths = (Path(binary_path).resolve(), Path(scenario_path).resolve())
        try:
            self._process = subprocess.Popen(
                [str(path) for path in self._source_paths],
                env={k: v for k, v in os.environ.items() if k != "TYPESAFE_API_KEY"},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
        except OSError as error:
            raise BridgeStartupError("could not start the Rust bridge") from error
        self._timeout_s = timeout_s
        self._lock = Lock()
        self._state: _OpeningState | None = None
        self._closed = False

    @property
    def source_paths(self) -> tuple[Path, Path]:
        """Absolute bridge binary and scenario paths used to start the process."""
        return self._source_paths

    def __enter__(self) -> "DualRoleEnvironment":
        """Return the active environment for use inside a context manager."""
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Close the bridge subprocess when the environment context exits."""
        self.close()

    def close(self) -> None:
        """Stop the bridge process while holding the session lock."""
        with self._lock:
            self._stop()

    def _stop(self, *, abort: bool = False, worker: Thread | None = None) -> None:
        """Close the session pipes and reap the Rust process, killing it when necessary."""
        if self._closed:
            return
        self._closed = True
        self._state = None
        stdin, stdout = self._process.stdin, self._process.stdout
        assert stdin is not None and stdout is not None
        if abort:
            self._process.kill()
        if worker is not None:
            worker.join()
        try:
            stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        finally:
            stdout.close()

    def _exchange(self, payload: bytes) -> JsonObject:
        """Send one request and decode its complete JSONL reply within the I/O deadline."""
        stdin, stdout = self._process.stdin, self._process.stdout
        assert stdin is not None and stdout is not None
        result: Queue[tuple[float, bytes | OSError]] = Queue(maxsize=1)

        def transfer() -> None:
            """Send the request over the bridge pipes and queue the response or I/O error with its completion time."""
            try:
                stdin.write(payload)
                stdin.flush()
                line = stdout.readline()
            except OSError as error:
                result.put((monotonic(), error))
            else:
                result.put((monotonic(), line))

        worker = Thread(target=transfer, daemon=True)
        deadline = monotonic() + self._timeout_s
        worker.start()
        try:
            completed_at, line = result.get(timeout=max(0.0, deadline - monotonic()))
        except Empty as error:
            self._stop(abort=True, worker=worker)
            raise TimeoutError("Rust bridge I/O deadline exceeded") from error
        except BaseException:
            self._stop(abort=True, worker=worker)
            raise
        worker.join()
        if completed_at > deadline:
            raise TimeoutError("Rust bridge I/O deadline exceeded")
        if isinstance(line, Exception):
            raise line
        if not line.endswith(b"\n"):
            raise EOFError("Rust bridge closed its output before a complete reply")
        return _load_json(line)

    def _ensure_open(self) -> None:
        """Reject operations on a bridge session that has already closed."""
        if self._closed:
            raise BridgeError("Rust bridge is closed")

    def reset(self, seed: int | None = None) -> TurnState:
        """Reset the simulation with an optional seed and store the confirmed opening state."""
        command: JsonObject = {"op": "reset"}
        if self._economic_context:
            command["economic_context"] = True
        if seed is not None:
            command["seed"] = _uint(seed)
        if self._command_limit is not None:
            command["decision_contract"] = {
                "version": self._decision_contract_version, "command_limit": self._command_limit,
            }
        with self._lock:
            self._ensure_open()
            turn = self._state.turn if self._state is not None else None
            try:
                state = _decode_state(_result_or_rejection(self._exchange(_json_line(command)), turn))
                if state.turn != 0:
                    raise ValueError("reset did not return the initial turn")
                opening = _OpeningState.from_state(state)
                if (
                    opening.command_limit != self._command_limit
                    or opening.decision_contract_version != self._decision_contract_version
                ):
                    raise ValueError("reset did not return the requested decision contract")
            except StepRejected as error:
                raise BridgeError(str(error)) from error
            except (OSError, EOFError, ValueError, KeyError, TypeError, RecursionError) as error:
                self._stop(abort=True)
                raise BridgeError(f"could not confirm Rust reset: {error}") from error
            self._state = opening
            return state

    def forecast(self, turn, settlement_id, actions, variants):
        """Read an actor-local counterfactual at the confirmed opening only."""
        command = dict(op="forecast", turn=turn, settlement_id=settlement_id,
                       actions=actions, variants=variants)
        with self._lock:
            self._ensure_open()
            if self._state is None or self._state.turn != turn:
                raise ValueError("stale forecast")
            return _result_or_rejection(self._exchange(_json_line(command)), turn)

    def step(self, request: TurnRequest) -> TurnResponse:
        """Serialize and submit decisions for both roles through the bridge."""
        return self.step_serialized(serialize_step_request(request))

    def step_serialized(self, payload: bytes) -> TurnResponse:
        """Submit recorded bytes verbatim, applying the same checks as a live step."""
        request = _decode_request(payload)
        with self._lock:
            self._ensure_open()
            opening = self._state
            if opening is None:
                raise RuntimeError("reset must be called before step")
            try:
                response, closing = _decode_step(
                    _result_or_rejection(self._exchange(payload), opening.turn),
                    request,
                    opening,
                )
            except (OSError, EOFError, ValueError, KeyError, TypeError, RecursionError) as error:
                self._stop(abort=True)
                raise StepOutcomeUnknown(f"could not confirm Rust step: {error}") from error
            self._state = closing
            return response
