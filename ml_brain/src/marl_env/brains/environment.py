"""Run one v2 turn at a time over the Rust bridge's JSONL subprocess."""

import json
import math
import subprocess
from collections.abc import Sequence
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic
from typing import Any

from ..environment import BridgeError
from .contracts import (
    JsonObject,
    NationDecision,
    SettlementDecision,
    TurnRequestV2,
    TurnResponseV2,
    TurnStateV2,
    _OpeningState,
    _array,
    _decode_state,
    _decode_step,
    _object,
    _uint,
)

_REJECTION_CODES = frozenset({
    "invalid_request", "unsupported_version", "wrong_session", "stale_turn",
    "episode_ended", "invalid_batch", "preflight_failed",
})


class StepRejected(BridgeError):
    """The bridge confirmed rejection before changing the world."""

    def __init__(self, code: str, message: str, turn: int | None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.turn = turn


class StepOutcomeUnknown(BridgeError):
    """The bridge did not confirm the step. The session has been closed."""


class BridgeStartupError(BridgeError):
    """The Rust process could not be started."""


def _json_line(value: JsonObject) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8") + b"\n"


def _unique_keys(pairs: list[tuple[str, Any]]) -> JsonObject:
    result: JsonObject = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("nonfinite JSON number")
    return parsed


def _load_json(payload: bytes) -> JsonObject:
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
    return [
        {actor_key: getattr(decision, actor_key), "actions": [dict(action) for action in decision.actions]}
        for decision in decisions
    ]


def serialize_step_request(request: TurnRequestV2) -> bytes:
    """Return canonical UTF-8 bytes for both live submission and the journal."""
    return _json_line({
        "op": "step_v2",
        "request": {
            "version": request.version,
            "turn": request.turn,
            "nation_decisions": _decision_payload(request.nation_decisions, "nation_id"),
            "settlement_decisions": _decision_payload(request.settlement_decisions, "settlement_id"),
        },
    })


def _decode_request(payload: bytes) -> TurnRequestV2:
    if not isinstance(payload, bytes) or not payload.endswith(b"\n") or payload.count(b"\n") != 1:
        raise ValueError("expected exactly one UTF-8 JSONL request")
    envelope = _load_json(payload)
    if envelope.keys() != {"op", "request"} or envelope["op"] != "step_v2":
        raise ValueError("expected a step_v2 envelope")
    request = _object(envelope["request"])
    if request.keys() != {"version", "turn", "nation_decisions", "settlement_decisions"}:
        raise ValueError("unexpected step_v2 request fields")

    def decisions(role: str) -> list[tuple[int, list[JsonObject]]]:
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

    return TurnRequestV2(
        _uint(request["turn"]),
        tuple(NationDecision(actor_id, actions) for actor_id, actions in decisions("nation")),
        tuple(SettlementDecision(actor_id, actions) for actor_id, actions in decisions("settlement")),
        _uint(request["version"], 32),
    )


def _result_or_rejection(envelope: JsonObject, expected_turn: int | None) -> JsonObject:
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
    ) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("bridge timeout must be finite and positive")
        self._source_paths = (Path(binary_path).resolve(), Path(scenario_path).resolve())
        try:
            self._process = subprocess.Popen(
                [str(path) for path in self._source_paths],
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
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._stop()

    def _stop(self, *, abort: bool = False, worker: Thread | None = None) -> None:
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
        stdin, stdout = self._process.stdin, self._process.stdout
        assert stdin is not None and stdout is not None
        result: Queue[tuple[float, bytes | OSError]] = Queue(maxsize=1)

        def transfer() -> None:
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
        if self._closed:
            raise BridgeError("Rust bridge is closed")

    def reset(self, seed: int | None = None) -> TurnStateV2:
        command: JsonObject = {"op": "reset_v2"}
        if seed is not None:
            command["seed"] = _uint(seed)
        with self._lock:
            self._ensure_open()
            turn = self._state.turn if self._state is not None else None
            try:
                state = _decode_state(_result_or_rejection(self._exchange(_json_line(command)), turn))
                if state.turn != 0:
                    raise ValueError("reset did not return the initial turn")
            except StepRejected as error:
                raise BridgeError(str(error)) from error
            except (OSError, EOFError, ValueError, KeyError, TypeError, RecursionError) as error:
                self._stop(abort=True)
                raise BridgeError(f"could not confirm Rust reset: {error}") from error
            self._state = _OpeningState.from_state(state)
            return state

    def step(self, request: TurnRequestV2) -> TurnResponseV2:
        return self.step_serialized(serialize_step_request(request))

    def step_serialized(self, payload: bytes) -> TurnResponseV2:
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
