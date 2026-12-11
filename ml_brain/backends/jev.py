"""Resolve typed V3 candidate packets with deadline-bound TypeSafe Choices."""

import json
import os
import re
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass
from http.client import HTTPSConnection
from math import isfinite
from struct import pack, unpack
from threading import Lock, Thread
from time import monotonic, perf_counter
from typing import Literal

from ..contracts import (
    DECISION_CONTRACT_VERSION, CandidateValue, DecisionContext, NationChoice, NationObservation,
    SettlementObservation,
)
from ..environment import _load_json
from ..policies.agents import BackendError
from ..policies.candidates import CandidatePacket, CandidateStage, InvalidChoiceError
from .base import BackendIdentity, ModelReply


_HOST = "api.typesafe.ai"
_PATH = "/v1/systemone"
_QUESTION = "decision"
_MAX_RESPONSE_BYTES = 1024 * 1024
MAX_CHOICE_OPTIONS = 255
DEFAULT_JEV_MODEL = "jev-1.14.0"
_GROUP_WIDTH = 16
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,255}")
_Transport = Callable[[bytes, str, float], bytes]

# Follow-up decisions reuse the chosen parameters and only the opening data
# relevant to the active command, such as the workforce for a staffing order.
_COMMAND_CONTEXT = {
    "break_alliance": ("diplomacy",),
    "break_trade_agreement": ("diplomacy",),
    "cancel_project": ("projects",),
    "construct": ("building_types", "inventory", "workforce"),
    "declare_embargo": ("diplomacy",),
    "declare_war": ("diplomacy", "military"),
    "demolish": ("buildings", "inventory", "workforce"),
    "disband_army": ("military",),
    "enact_decree": ("decrees",),
    "lift_embargo": ("diplomacy",),
    "merge_armies": ("military",),
    "move_army": ("military", "diplomacy"),
    "order_caravan": ("inventory", "gold", "trade", "trade_partners"),
    "propose_treaty": ("diplomacy",),
    "publish_market_offers": ("inventory", "gold", "trade"),
    "recruit_units": ("military", "settlements", "treasury"),
    "respond_to_proposal": ("diplomacy",),
    "revoke_decree": ("decrees",),
    "set_building_recipe": ("buildings", "building_types", "inventory"),
    "set_building_workers": ("buildings", "workforce"),
    "set_storage_order": ("inventory", "needs_per_turn"),
    "set_tax_rate": ("tax_rate", "treasury"),
    "split_army": ("military",),
    "subsidize": ("stock", "treasury", "settlements"),
    "upgrade": ("buildings", "building_types", "inventory"),
}


class JevError(RuntimeError):
    """The provider request failed."""


@dataclass(frozen=True)
class JevAnswer:
    choice: str | None
    input_tokens: int | None
    output_tokens: int | None
    model: str | None


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if not isfinite(remaining) or remaining <= 0:
        raise TimeoutError("TypeSafe decision deadline elapsed")
    return remaining


def _post(body: bytes, api_key: str, deadline: float) -> bytes:
    connection = HTTPSConnection(_HOST, timeout=_remaining(deadline))
    connection.set_debuglevel(0)
    try:
        connection.connect()
        connection.sock.settimeout(_remaining(deadline))
        connection.request("POST", _PATH, body=body, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Connection": "close",
        })
        connection.sock.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            if response.status != 200:
                raise JevError(f"TypeSafe HTTP request failed ({response.status})")
            data = bytearray()
            while True:
                # The response may already have detached the socket from the
                # connection. The caller still enforces the absolute deadline.
                remaining = _remaining(deadline)
                if connection.sock is not None:
                    connection.sock.settimeout(remaining)
                chunk = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(data)))
                if not chunk:
                    return bytes(data)
                data.extend(chunk)
                if len(data) > _MAX_RESPONSE_BYTES:
                    raise ValueError("TypeSafe response exceeds the size limit")
    finally:
        connection.close()


def _token_count(usage: dict, key: str) -> int | None:
    count = usage.get(key)
    return count if type(count) is int and count >= 0 else None


def _decode(data: bytes, options: Mapping[str, str], api_key: str) -> JevAnswer:
    if not isinstance(data, bytes) or len(data) > _MAX_RESPONSE_BYTES:
        raise JevError("invalid TypeSafe Choice response")
    try:
        payload = _load_json(data)
    except (TypeError, ValueError, RecursionError):
        raise JevError("invalid TypeSafe Choice response") from None
    answers = payload.get("answers")
    answer = answers.get(_QUESTION) if isinstance(answers, dict) else None
    choice = answer.get("choice") if isinstance(answer, dict) and answer.get("type") == "choice" else None
    if type(choice) is not str or choice not in options:
        choice = None
    model = payload.get("model")
    if type(model) is not str or not _MODEL_ID.fullmatch(model) or api_key and api_key in model:
        model = None
    usage = payload.get("usage")
    if type(usage) is not dict:
        usage = {}
    return JevAnswer(choice, _token_count(usage, "input_tokens"), _token_count(usage, "output_tokens"), model)


def _describe(
    parameter: str, value: CandidateValue, observation: NationObservation | SettlementObservation,
) -> str:
    if parameter == "rate_bits":
        rate = unpack(">f", pack(">I", value))[0]
        return f"{rate:.8g} tax fraction ({value} rate bits)"
    if parameter == "site":
        return f"Site {value} at {json.dumps(observation['territory'][value]['position'])}"
    return json.dumps(value, ensure_ascii=False)


def _select(
    stage: CandidateStage, describe: Callable[[CandidateValue], str],
    ask: Callable[[str, Mapping[str, str]], str],
) -> CandidateValue:
    options = stage.options
    lower, upper = 0, len(options)
    if upper == 0:
        raise InvalidChoiceError("the V3 candidate parameter has no available values")
    if upper == 1:
        return options[0]
    if stage.parameter == "type":
        criteria = {
            kind: "Finish the packet without adding a command" if kind == "stop" else kind.replace("_", " ")
            for kind in options
        }
        return ask("Which available command should the actor add next? Choose stop when the packet should end.", criteria)

    while upper - lower > _GROUP_WIDTH:
        size = upper - lower
        width = (size + _GROUP_WIDTH - 1) // _GROUP_WIDTH
        groups = {
            f"group_{index}": (start, min(start + width, upper))
            for index, start in enumerate(range(lower, upper, width))
        }
        criteria = {
            key: f"{end - start} allowed values, from {describe(options[start])} through {describe(options[end - 1])}"
            for key, (start, end) in groups.items()
        }
        lower, upper = groups[ask(f"Which group contains the best allowed value for {stage.parameter}?", criteria)]
    if upper - lower == 1:
        return options[lower]
    criteria = {f"value_{index}": describe(options[index]) for index in range(lower, upper)}
    question = (
        "Should the actor add another item or finish this command?"
        if stage.parameter == "more" else f"Which allowed value should the actor use for {stage.parameter}?"
    )
    return options[int(ask(question, criteria).removeprefix("value_"))]


class JevBackend:
    """Send only named Choice options to the configured TypeSafe model."""

    def __init__(self, model: str = DEFAULT_JEV_MODEL, *, transport: _Transport | None = None) -> None:
        """Read the process credential unless an offline transport was supplied."""
        if type(model) is not str or not _MODEL_ID.fullmatch(model):
            raise ValueError("a TypeSafe model ID is required")
        key = os.environ.get("TYPESAFE_API_KEY", "").strip()
        if (not key and transport is None) or any(not 33 <= ord(char) <= 126 for char in key):
            raise ValueError("a valid TYPESAFE_API_KEY environment variable is required")
        if key and key in model:
            raise ValueError("the configured TypeSafe model ID contains credential material")
        self._model = model
        self._api_key: str | None = key
        self._transport = _post if transport is None else transport
        self._lock = Lock()
        self._pending: Future[JevAnswer] | None = None

    def identity(self) -> BackendIdentity:
        revision = self._model if re.fullmatch(r"jev-\d+\.\d+\.\d+", self._model) else None
        return BackendIdentity("typesafe", self._model, revision, settings={"question_type": "choice"})

    def close(self) -> None:
        with self._lock:
            self._api_key = None

    def choose(
        self, state: str, instructions: str, criteria: Mapping[str, str], deadline: float, *,
        on_request: Callable[[], None] | None = None,
    ) -> JevAnswer:
        """Resolve one Choice without retries and share the caller's absolute deadline."""
        _remaining(deadline)
        if not 2 <= len(criteria) <= MAX_CHOICE_OPTIONS:
            raise ValueError(f"TypeSafe Choice requires 2 to {MAX_CHOICE_OPTIONS} options")
        options = dict(criteria)
        body = json.dumps({
            "state": state,
            "model": self._model,
            "questions": {_QUESTION: {
                "type": "choice", "instructions": instructions, "criteria": options,
            }},
        }, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")

        def run(api_key: str) -> None:
            try:
                data = self._transport(body, api_key, deadline)
                _remaining(deadline)
            except TimeoutError:
                future.set_exception(TimeoutError("TypeSafe decision deadline elapsed"))
            except Exception:
                # Error messages, bodies and headers from the transport are untrusted.
                future.set_exception(JevError("TypeSafe request failed"))
            else:
                try:
                    future.set_result(_decode(data, options, api_key))
                except JevError as error:
                    future.set_exception(error)

        with self._lock:
            if self._api_key is None:
                raise JevError("TypeSafe backend is closed")
            if self._pending is not None and not self._pending.done():
                raise TimeoutError("previous TypeSafe request is still running")
            _remaining(deadline)
            future: Future[JevAnswer] = Future()
            Thread(target=run, args=(self._api_key,), daemon=True).start()
            self._pending = future
        if on_request is not None:
            on_request()
        return future.result(timeout=_remaining(deadline))

    def decide_candidates(
        self, observation: NationObservation | SettlementObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> NationChoice:
        """Assemble and account for one ordered V3 decision under the actor deadline."""
        started = perf_counter()
        calls = 0
        model = None
        input_tokens: int | None = 0
        output_tokens: int | None = 0
        status: Literal["ok", "error", "timeout"] = "error"

        def report(reply_status: Literal["ok", "error", "timeout", "pending"]) -> None:
            if on_reply is not None:
                on_reply(ModelReply(
                    "", status=reply_status, elapsed_s=perf_counter() - started,
                    input_tokens=input_tokens if reply_status != "pending" else None,
                    output_tokens=output_tokens if reply_status != "pending" else None,
                    model=model, api_calls=calls,
                ))

        def count_request() -> None:
            nonlocal calls
            calls += 1
            report("pending")

        def ask(question: str, criteria: Mapping[str, str]) -> str:
            nonlocal model, input_tokens, output_tokens
            prior_calls = calls
            try:
                answer = self.choose(state, question, criteria, context.deadline, on_request=count_request)
            except (TimeoutError, JevError):
                if calls > prior_calls:
                    input_tokens = output_tokens = None
                raise
            input_tokens = (
                input_tokens + answer.input_tokens if input_tokens is not None and answer.input_tokens is not None
                else None
            )
            output_tokens = (
                output_tokens + answer.output_tokens if output_tokens is not None and answer.output_tokens is not None
                else None
            )
            if answer.model is not None:
                if model is not None and model != answer.model:
                    model = None
                    raise JevError("TypeSafe model changed during the decision")
                model = answer.model
            if answer.choice is None:
                raise JevError("invalid TypeSafe Choice response")
            return answer.choice

        try:
            if context.decision_contract_version != DECISION_CONTRACT_VERSION:
                raise InvalidChoiceError("TypeSafe Jev requires decision contract V3")
            packet = CandidatePacket(observation, context)
            selected: list[tuple[str, CandidateValue]] = []
            while (stage := packet.stage) is not None:
                _remaining(context.deadline)
                actions = packet.choice().get("actions", ())
                state_data = {
                    "role": context.role,
                    "actor_id": context.entity_id,
                    "turn": context.turn,
                    "commands_remaining": context.command_limit - len(actions),
                    "ordered_commands": actions,
                }
                if stage.parameter == "type":
                    selected.clear()
                    state_data["opening_observation"] = observation
                else:
                    kind = selected[0][1]
                    state_data["selected_parameters"] = selected
                    state_data["opening_observation"] = {
                        field: observation[field] for field in _COMMAND_CONTEXT.get(kind, ()) if field in observation
                    }
                state = json.dumps(state_data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                value = _select(stage, lambda item: _describe(stage.parameter, item, observation), ask)
                packet.choose(value)
                selected.append((stage.parameter, value))
            _remaining(context.deadline)
            status = "ok"
            return packet.choice()
        except TimeoutError:
            status = "timeout"
            raise
        except JevError as error:
            raise BackendError(str(error)) from None
        finally:
            report(status)
