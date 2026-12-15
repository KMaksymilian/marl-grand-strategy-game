"""Local open-weights models served by Ollama, one deadline-bound request per decision.

Ollama (https://ollama.com) runs quantized models such as ``qwen2.5:7b`` on the
local GPU and constrains the reply to the decision's JSON schema. The server
must be running (``ollama serve`` or the desktop app) with the model pulled
(``ollama pull qwen2.5:7b``).
"""

import json
from concurrent.futures import Future
from dataclasses import replace
from http.client import HTTPConnection
from math import isfinite
from threading import Lock, Thread
from time import monotonic

from ..contracts import JsonObject
from ..environment import _load_json
from ..policies.codec import MAX_REPLY_BYTES
from .base import BackendIdentity, ModelReply, ModelRequest

_PATH = "/api/chat"
_MAX_RESPONSE_BYTES = 1024 * 1024


def _tokens(payload: JsonObject, key: str) -> int | None:
    """Return a token count only when it is a nonnegative integer."""
    value = payload.get(key)
    return value if type(value) is int and value >= 0 else None


def _response(data: bytes, context_tokens: int) -> ModelReply:
    """Parse a non-streamed chat reply; a cut-off prompt or reply is an error."""
    payload = _load_json(data)
    model = payload.get("model") if isinstance(payload.get("model"), str) else None
    input_tokens = _tokens(payload, "prompt_eval_count")
    output_tokens = _tokens(payload, "eval_count")
    reply = ModelReply(
        "", status="error", model=model, input_tokens=input_tokens, output_tokens=output_tokens,
    )
    message = payload.get("message")
    if payload.get("done") is not True or not isinstance(message, dict):
        return reply
    # Ollama silently drops the start of a prompt longer than the context, and
    # stops a reply at the token limit: neither leaves a usable decision.
    if payload.get("done_reason") != "stop":
        return reply
    if input_tokens is not None and input_tokens + (output_tokens or 0) >= context_tokens:
        return reply
    text = message.get("content")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_REPLY_BYTES:
        return reply
    return replace(reply, status="ok", text=text)


def _remaining(deadline: float) -> float:
    """Return the remaining monotonic time in seconds or raise when the deadline has elapsed."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("Ollama response deadline elapsed")
    return remaining


class OllamaBackend:
    """Use a model of a local Ollama server without retries.

    At temperature 0 a prompt always gets the same reply; above it the reply
    is sampled, seeded by the actor's policy seed for the turn, so that a run
    can still be repeated.
    """

    def __init__(
        self,
        *,
        model: str,
        host: str = "localhost",
        port: int = 11434,
        context_tokens: int = 16384,
        max_output_tokens: int = 512,
        temperature: float = 0.0,
    ) -> None:
        """Validate the model, server address and token limits."""
        if not isinstance(model, str) or not model or any(char.isspace() for char in model):
            raise ValueError("an Ollama model name is required, e.g. qwen2.5:7b")
        if not isinstance(host, str) or not host or any(char.isspace() for char in host):
            raise ValueError("host must be a server name")
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("port must be a TCP port")
        for name, value in (("context_tokens", context_tokens), ("max_output_tokens", max_output_tokens)):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if type(temperature) not in (int, float) or not isfinite(temperature) or not 0 <= temperature <= 2:
            raise ValueError("temperature must be between 0 and 2")
        if max_output_tokens >= context_tokens:
            raise ValueError("max_output_tokens must leave room for the prompt in context_tokens")
        self._model = model
        self._host = host
        self._port = port
        self._context_tokens = context_tokens
        self._max_output_tokens = max_output_tokens
        self._temperature = float(temperature)
        self._lock = Lock()
        self._closed = False
        self._pending: Future[ModelReply] | None = None

    def identity(self) -> BackendIdentity:
        """Return the model and the inference settings recorded for an episode."""
        return BackendIdentity("ollama", self._model, settings={
            "context_tokens": self._context_tokens,
            "max_output_tokens": self._max_output_tokens,
            "decoding": "greedy" if self._temperature == 0 else "sampled",
            "temperature": self._temperature,
            "structured_output": "json_schema",
        })

    def close(self) -> None:
        """Refuse further requests; the Ollama server keeps running."""
        with self._lock:
            self._closed = True

    def generate(self, request: ModelRequest, deadline: float) -> ModelReply:
        """Run at most one request at a time and return its reply before the deadline."""
        started = monotonic()
        if not isfinite(deadline) or deadline <= started:
            return ModelReply("", status="timeout", elapsed_s=0.0)

        def run(future: Future[ModelReply]) -> None:
            """Post the request and publish its result or failure with the elapsed time."""
            try:
                reply = self._post(self._body(request), deadline)
            except TimeoutError:
                reply = ModelReply("", status="timeout")
            except Exception:
                reply = ModelReply("", status="error")
            finished = monotonic()
            if finished >= deadline:
                reply = ModelReply("", status="timeout")
            future.set_result(replace(reply, elapsed_s=finished - started))

        with self._lock:
            if self._closed:
                return ModelReply("", status="error", elapsed_s=monotonic() - started)
            if self._pending is not None and not self._pending.done():
                return ModelReply("", status="timeout", elapsed_s=monotonic() - started)
            future: Future[ModelReply] = Future()
            Thread(target=run, args=(future,), daemon=True).start()
            self._pending = future
        try:
            return future.result(timeout=_remaining(deadline))
        except TimeoutError:
            # The model may still be generating; no later call starts until
            # this request has finished.
            return ModelReply("", status="timeout", elapsed_s=monotonic() - started)

    def _body(self, request: ModelRequest) -> bytes:
        """Encode a chat request whose reply must match the decision schema."""
        return json.dumps({
            "model": self._model,
            "messages": [{"role": "user", "content": request.prompt}],
            "format": request.response_schema,
            "stream": False,
            "options": {
                "temperature": self._temperature,
                "seed": request.policy_seed % 2**31,
                "num_ctx": self._context_tokens,
                "num_predict": self._max_output_tokens,
            },
        }, allow_nan=False, separators=(",", ":")).encode("utf-8")

    def _post(self, body: bytes, deadline: float) -> ModelReply:
        """Send the request and read a size-limited reply within the deadline."""
        connection = HTTPConnection(self._host, self._port, timeout=_remaining(deadline))
        try:
            connection.request("POST", _PATH, body=body, headers={
                "Content-Type": "application/json", "Accept": "application/json", "Connection": "close",
            })
            if connection.sock is not None:
                connection.sock.settimeout(_remaining(deadline))
            with connection.getresponse() as response:
                if response.status != 200:
                    return ModelReply("", status="error")
                result = bytearray()
                while True:
                    _remaining(deadline)
                    data = response.read1(min(65536, _MAX_RESPONSE_BYTES + 1 - len(result)))
                    if not data:
                        return _response(bytes(result), self._context_tokens)
                    result.extend(data)
                    if len(result) > _MAX_RESPONSE_BYTES:
                        return ModelReply("", status="error")
        finally:
            connection.close()
