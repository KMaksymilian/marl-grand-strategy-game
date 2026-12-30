"""OpenAI Responses backend with one deadline-bound request per decision."""

import json
import os
import re
from concurrent.futures import Future
from dataclasses import replace
from http.client import HTTPSConnection
from math import isfinite
from threading import Lock, Thread
from time import monotonic

from ml_brain.encoding.language_models.codec import MAX_REPLY_BYTES
from ml_brain.connection.contracts import JsonObject
from ml_brain.connection.environment import _load_json
from .base import BackendIdentity, CallMetrics, ModelReply, ModelRequest

_HOST = "api.openai.com"
_PATH = "/v1/responses"
_FORMAT_NAME = "marl_brains_decision_v1"
_MAX_RESPONSE_BYTES = 1024 * 1024
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,255}\Z")
_INSTRUCTIONS = (
    "Follow the observation and permitted decisions in the input, but use the provider's outer "
    'object with a single "decision" property. For a subsidize action include both gold and '
    "resources, using null when an optional field is omitted. A resources object in the input "
    'schema is encoded as an array of {"resource":"ResourceName","amount":integer} entries. '
    "Use each resource at most once."
)


def _closed_object(properties: JsonObject) -> JsonObject:
    """Build a strict JSON object schema that requires exactly the supplied properties."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _provider_schema(schema: JsonObject) -> JsonObject:
    """Translate the decision schema into the strict subset accepted by OpenAI Responses."""
    # The Responses strict schema subset uses nested anyOf, requires all object
    # fields, and does not support free-form dictionary keys.
    if "oneOf" in schema:
        return {"anyOf": [_provider_schema(option) for option in schema["oneOf"]]}
    kind = schema["type"]
    if kind == "object":
        if "propertyNames" in schema:
            return {
                "type": "array",
                "items": _closed_object({
                    "resource": _provider_schema(schema["propertyNames"]),
                    "amount": _provider_schema(schema["additionalProperties"]),
                }),
            }
        required = schema["required"]
        properties = {}
        for key, spec in schema["properties"].items():
            field = _provider_schema(spec)
            properties[key] = field if key in required else {"anyOf": [field, {"type": "null"}]}
        return _closed_object(properties)
    if kind == "array":
        return {"type": "array", "items": _provider_schema(schema["items"])}
    if "const" in schema:
        return {"type": kind, "enum": [schema["const"]]}
    if "enum" in schema:
        return {"type": kind, "enum": schema["enum"]}
    # The shared DecisionCodec applies the original numeric ranges and patterns.
    return {"type": kind}


def _resource_map(entries: object) -> JsonObject:
    """Convert provider resource entries to a resource map, rejecting malformed or duplicate names."""
    if type(entries) is not list:
        raise ValueError("invalid resource list")
    resources = {}
    for entry in entries:
        if type(entry) is not dict or entry.keys() != {"resource", "amount"}:
            raise ValueError("invalid resource entry")
        name = entry["resource"]
        if type(name) is not str or name in resources:
            raise ValueError("invalid or duplicate resource")
        resources[name] = entry["amount"]
    return resources


def _choice_text(text: str) -> str:
    """Unwrap and normalize provider output into codec JSON, returning empty text for malformed output."""
    try:
        if len(text) > MAX_REPLY_BYTES:
            return ""
        payload = text.encode("utf-8")
        if len(payload) > MAX_REPLY_BYTES:
            return ""
        wrapper = _load_json(payload)
        if wrapper.keys() != {"decision"} or type(wrapper["decision"]) is not dict:
            return ""
        choice = wrapper["decision"]
        actions = choice.get("actions")
        if type(actions) is list:
            for action in actions:
                if type(action) is dict and action.get("type") == "subsidize":
                    for field in ("resources", "gold"):
                        if action[field] is None:
                            del action[field]
                    if "resources" in action:
                        action["resources"] = _resource_map(action["resources"])
        selections = choice.get("selections")
        if type(selections) is list:
            for selection in selections:
                if type(selection) is dict and selection.get("type") == "subsidize" and "resources" in selection:
                    selection["resources"] = _resource_map(selection["resources"])
        return json.dumps(choice, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (ValueError, KeyError, RecursionError):
        return ""


def _message_content(output: object) -> JsonObject:
    """Extract the sole content part of a completed assistant message while ignoring reasoning items."""
    if type(output) is not list or any(type(item) is not dict for item in output):
        return {}
    messages = [item for item in output if item.get("type") != "reasoning"]
    if len(messages) != 1:
        return {}
    (message,) = messages
    if (
        message.get("type") != "message"
        or message.get("role") != "assistant"
        or message.get("status") != "completed"
    ):
        return {}
    parts = message.get("content")
    if type(parts) is not list or len(parts) != 1 or type(parts[0]) is not dict:
        return {}
    return parts[0]


def _tokens(usage: JsonObject, key: str) -> int | None:
    """Return a provider token count only when it is a nonnegative integer."""
    value = usage.get(key)
    return value if type(value) is int and value >= 0 else None


def _response(data: bytes, api_key: str, call: CallMetrics) -> ModelReply:
    """Parse reply status, decision text, and token counts while suppressing credential echoes."""
    payload = _load_json(data)
    model = payload.get("model")
    if not isinstance(model, str) or not _MODEL_ID.fullmatch(model) or api_key in model:
        model = None
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    details = usage.get("input_tokens_details")
    call = replace(call, input_tokens=_tokens(usage, "input_tokens"), output_tokens=_tokens(usage, "output_tokens"),
                   cached_tokens=_tokens(details, "cached_tokens") if isinstance(details, dict) else None)
    reply = ModelReply(
        "", status="error", model=model,
        input_tokens=call.input_tokens, output_tokens=call.output_tokens, api_calls=1, calls=(call,),
    )
    if payload.get("status") != "completed":
        return reply
    content = _message_content(payload.get("output"))
    if content.get("type") == "refusal" and isinstance(content.get("refusal"), str):
        return replace(reply, status="refused")
    if content.get("type") == "output_text" and isinstance(content.get("text"), str):
        text = _choice_text(content["text"])
        return replace(reply, status="ok", text="" if api_key in text else text)
    return reply


def _remaining(deadline: float) -> float:
    """Return the remaining monotonic time in seconds or raise when the deadline has elapsed."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("OpenAI response deadline elapsed")
    return remaining


def _post(body: bytes, api_key: str, deadline: float, call: CallMetrics) -> ModelReply:
    """Send an HTTPS request and decode its size-limited response within the shared deadline."""
    start = monotonic()
    connection = HTTPSConnection(_HOST, timeout=_remaining(deadline))
    connection.set_debuglevel(0)
    try:
        connection.connect()
        remaining = _remaining(deadline)
        if connection.sock is not None:
            connection.sock.settimeout(remaining)
        connection.request("POST", _PATH, body=body, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Connection": "close",
        })
        _remaining(deadline)
        with connection.getresponse() as response:
            if response.status != 200:
                return ModelReply("", status="error")
            result = bytearray()
            while True:
                _remaining(deadline)
                data = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(result)))
                if not data:
                    received = monotonic()
                    reply = _response(bytes(result), api_key, replace(call, transport_s=received - start))
                    return replace(reply, calls=(replace(reply.calls[0], decode_s=monotonic() - received),))
                result.extend(data)
                if len(result) > _MAX_RESPONSE_BYTES:
                    return ModelReply("", status="error")
    finally:
        connection.close()


class OpenAIBackend:
    """Use a configured OpenAI model without redirects, retries or request logging."""

    def __init__(self, *, model: str, max_output_tokens: int = 512) -> None:
        """Validate the model and token cap, read its credential, and initialize pending-request state."""
        if not isinstance(model, str) or not _MODEL_ID.fullmatch(model):
            raise ValueError("an OpenAI model ID is required")
        if type(max_output_tokens) is not int or max_output_tokens < 1:
            raise ValueError("max_output_tokens must be a positive integer")
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key or not api_key.isascii() or any(char.isspace() for char in api_key):
            raise ValueError("a valid OPENAI_API_KEY is required")
        if api_key in model:
            raise ValueError("the configured model ID contains credential material")
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._api_key: str | None = api_key
        self._lock = Lock()
        self._pending: Future[ModelReply] | None = None

    def identity(self) -> BackendIdentity:
        """Return the configured model and the response settings recorded for an episode."""
        return BackendIdentity("openai", self._model, settings={
            "max_output_tokens": self._max_output_tokens, "response_format": _FORMAT_NAME, "store": False,
        })

    def close(self) -> None:
        """Clear the API key under the lock so future calls cannot start a request."""
        with self._lock:
            self._api_key = None

    def generate(self, request: ModelRequest, deadline: float) -> ModelReply:
        """Run at most one HTTP request at a time and return its reply before the deadline."""
        started = monotonic()
        if not isfinite(deadline) or deadline <= started:
            return ModelReply("", status="timeout", elapsed_s=0.0)

        def run(api_key: str, future: Future[ModelReply]) -> None:
            """Post the model request and publish its result or failure with elapsed time."""
            call = None
            try:
                encoding = monotonic()
                body = self._body(request)
                call = CallMetrics("structured", 0, None, 1, len(request.prompt.encode()), len(body),
                                   monotonic() - encoding, encoding - started)
                reply = _post(body, api_key, deadline, call)
            except TimeoutError:
                reply = ModelReply("", status="timeout")
            except Exception:
                # Exceptions and provider response bodies can echo request data.
                reply = ModelReply("", status="error")
            finished = monotonic()
            if call is not None and not reply.calls:
                reply = replace(reply, api_calls=1, calls=(call,))
            if finished >= deadline:
                reply = replace(reply, text="", status="timeout")
            future.set_result(replace(reply, elapsed_s=finished - started))

        with self._lock:
            if self._api_key is None:
                return ModelReply("", status="error", elapsed_s=monotonic() - started)
            if self._pending is not None and not self._pending.done():
                return ModelReply("", status="timeout", elapsed_s=monotonic() - started)
            future: Future[ModelReply] = Future()
            Thread(target=run, args=(self._api_key, future), daemon=True).start()
            self._pending = future
        try:
            return future.result(timeout=_remaining(deadline))
        except TimeoutError:
            # DNS or a blocked socket can outlive the caller's deadline. No later
            # call starts until that single transport worker has finished.
            return ModelReply("", status="timeout", elapsed_s=monotonic() - started)

    def _body(self, request: ModelRequest) -> bytes:
        """Encode a Responses request that requires strict structured output and disables response storage."""
        return _encode_body(request, self._model, self._max_output_tokens, _INSTRUCTIONS)


def _encode_body(request, model, max_output_tokens, instructions):
    return json.dumps({
        "model": model,
        "input": request.prompt,
        "instructions": instructions,
        "max_output_tokens": max_output_tokens,
        "store": False,
        "text": {"format": {
            "type": "json_schema",
            "name": _FORMAT_NAME,
            "strict": True,
            "schema": _closed_object({"decision": _provider_schema(request.response_schema)}),
        }},
    }, allow_nan=False, separators=(",", ":")).encode("utf-8")
