"""Use a Chat Completions endpoint as a local-observation settlement policy."""

import json
import math
import os
import re
from http.client import HTTPException
from time import perf_counter
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .environment import Action, Observation


_MAX_RESPONSE_BYTES = 1_048_576
_ACTION_FIELDS = {
    "construct": {"building_type": "string", "position": "{x: i32, y: i32}"},
    "upgrade": {"building_id": "u32", "building_type": "string"},
    "cancel_project": {"project_id": "u32"},
    "set_building_workers": {"building_id": "u32", "workers": "u32"},
    "set_storage_order": {"order": "material list"},
    "set_building_recipe": {"building_id": "u32", "recipe_id": "string"},
    "publish_market_offers": {"offers": "offer list"},
    "clear_market_offers": {},
    "order_caravan": {"receiver_id": "u32", "offers": "offer list"},
    "demolish": {"building_id": "u32"},
}
_PROMPT = (
    'Choose actions for the settlement in the local JSON observation. '
    'Aim to sustain population and satisfy its needs. Reply with one JSON object: '
    '{"actions":[{"type":"clear_market_offers"}]}. An empty actions list skips the turn. '
    'For each action type, supply exactly the fields listed here: '
    f'{json.dumps(_ACTION_FIELDS, separators=(",", ":"))}. '
    'Unsigned 32-bit values (u32) and signed 32-bit values (i32) are JSON integers. '
    'An offer has resource (an UpperCamelCase material ID), side ("buy" or "sell"), '
    'units (u32), and price_per_unit (u32). A material list contains material IDs.'
)


def _uint32(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**32


def _position(value: object) -> bool:
    return (
        isinstance(value, dict) and value.keys() == {"x", "y"}
        and all(type(axis) is int and -(2**31) <= axis < 2**31 for axis in value.values())
    )


def _resource(value: object) -> bool:
    return isinstance(value, str) and value != "Gold" and re.fullmatch(r"[A-Z][A-Za-z0-9]*", value) is not None


def _offers(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(offer, dict) and offer.keys() == {"resource", "side", "units", "price_per_unit"}
        and _resource(offer["resource"]) and offer["side"] in ("buy", "sell")
        and _uint32(offer["units"]) and _uint32(offer["price_per_unit"])
        for offer in value
    )


_VALIDATE_FIELD = {
    "u32": _uint32,
    "string": lambda value: isinstance(value, str),
    "{x: i32, y: i32}": _position,
    "material list": lambda value: isinstance(value, list) and all(map(_resource, value)),
    "offer list": _offers,
}


def _valid_action(action: object) -> bool:
    if not isinstance(action, dict) or not isinstance(action.get("type"), str):
        return False
    fields = _ACTION_FIELDS.get(action["type"])
    return (
        fields is not None and action.keys() == {"type", *fields}
        and all(_VALIDATE_FIELD[field_type](action[field]) for field, field_type in fields.items())
    )


def _actions(envelope: dict) -> list[Action]:
    choices = envelope.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("missing completion")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise ValueError("missing completion content")
    if choice.get("finish_reason") not in (None, "stop") or message.get("refusal"):
        raise ValueError("incomplete or refused completion")
    decision = json.loads(message["content"])
    if not isinstance(decision, dict) or decision.keys() != {"actions"}:
        raise ValueError("expected an actions object")
    actions = decision["actions"]
    if not isinstance(actions, list) or not all(map(_valid_action, actions)):
        raise ValueError("invalid action shape")
    return actions


def _token_count(usage: dict, key: str) -> int | None:
    value = usage.get(key)
    return value if _uint32(value) else None


class LlmPolicy:
    """Track usage and limit billable calls with one instance per episode."""

    def __init__(
        self,
        endpoint: str,
        model: str,
        *,
        token_env: str | None = None,
        timeout: float = 15.0,
        max_calls: int = 100,
        input_cost_per_million: float | None = None,
        output_cost_per_million: float | None = None,
        instructions: str = "",
        max_output_tokens: int = 512,
    ):
        address = urlsplit(endpoint)
        if address.scheme not in ("http", "https") or not address.hostname or address.username is not None:
            raise ValueError("endpoint must be an HTTP(S) URL without embedded credentials")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model must be a non-empty name")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        if type(max_calls) is not int or max_calls < 0:
            raise ValueError("max_calls must be a nonnegative integer")
        if type(max_output_tokens) is not int or max_output_tokens <= 0:
            raise ValueError("max_output_tokens must be a positive integer")
        rates = (input_cost_per_million, output_cost_per_million)
        if rates != (None, None) and not all(
            type(rate) in (float, int) and math.isfinite(rate) and rate >= 0 for rate in rates
        ):
            raise ValueError("supply both finite, nonnegative token prices, or neither")
        if not isinstance(instructions, str):
            raise ValueError("instructions must be text")
        self._endpoint = endpoint
        self._model = model
        self._token_env = token_env
        self._timeout = timeout
        self._max_output_tokens = max_output_tokens
        self._prompt = f"{_PROMPT}\nPolicy instructions: {instructions}" if instructions else _PROMPT
        self._remaining_calls = max_calls
        self._input_rate = input_cost_per_million
        self._output_rate = output_cost_per_million
        self._usage: list[dict] = []

    def actions(self, observation: Observation) -> list[Action]:
        if self._remaining_calls == 0:
            self._record("budget_exhausted")
            return []
        token = os.environ.get(self._token_env) if self._token_env is not None else None
        if self._token_env is not None and not token:
            self._record("api_error")
            return []
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._prompt},
                {"role": "user", "content": json.dumps(observation, allow_nan=False)},
            ],
            "response_format": {"type": "json_object"},
            "max_completion_tokens": self._max_output_tokens,
        }
        request = Request(self._endpoint, data=json.dumps(payload).encode("utf-8"), headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        if token:
            request.add_unredirected_header("Authorization", f"Bearer {token}")

        self._remaining_calls -= 1
        start = perf_counter()
        try:
            with urlopen(request, timeout=self._timeout) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (OSError, HTTPException, ValueError) as error:
            if isinstance(error, HTTPError):
                error.close()
            self._record("api_error", start=start)
            return []

        usage = {}
        try:
            if len(body) > _MAX_RESPONSE_BYTES:
                raise ValueError("completion exceeds size limit")
            envelope = json.loads(body)
            if not isinstance(envelope, dict):
                raise ValueError("expected a completion object")
            if isinstance(envelope.get("usage"), dict):
                usage = envelope["usage"]
            if envelope.get("error"):
                self._record("api_error", start=start, usage=usage)
                return []
            actions = _actions(envelope)
        except (ValueError, RecursionError):
            self._record("invalid_response", start=start, usage=usage)
            return []
        self._record("ok", start=start, usage=usage)
        return actions

    def _record(self, status: str, *, start: float | None = None, usage: dict | None = None) -> None:
        usage = usage or {}
        input_tokens = _token_count(usage, "prompt_tokens")
        output_tokens = _token_count(usage, "completion_tokens")
        cost = None
        if input_tokens is not None and output_tokens is not None and self._input_rate is not None:
            estimate = input_tokens / 1_000_000 * self._input_rate + output_tokens / 1_000_000 * self._output_rate
            cost = estimate if math.isfinite(estimate) else None
        self._usage.append({
            "status": status,
            "latency_seconds": perf_counter() - start if start is not None else 0.0,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost": cost,
            "request_made": start is not None,
        })

    def drain_usage(self) -> list[dict]:
        usage, self._usage = self._usage, []
        return usage
