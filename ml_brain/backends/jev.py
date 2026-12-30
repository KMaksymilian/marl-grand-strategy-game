"""TypeSafe System One backend for typed V3 packets."""

import re
from concurrent.futures import Future
from dataclasses import asdict, replace
from threading import BoundedSemaphore, Thread
from time import perf_counter

from ml_brain.connection.contracts import DECISION_CONTRACT_VERSION
from ml_brain.connection.environment import _load_json
from ml_brain.backends.jev_config import require_api_key, transport_api_key
from ..policies.agents import BackendError
from ..policies.candidates import InvalidChoiceError
from ..policies.discretization import policy_packet
from ..policies.space import PolicySpace
from ml_brain.encoding.observations import CatalogCache, compact as encode
from .base import BackendIdentity, CallMetrics, ModelReply
from ml_brain.strategies.jev_plan import question, resolve_packet
from .jev_transport import MAX_RESPONSE_BYTES, JevHTTPError, JevTransport, _remaining

DEFAULT_JEV_MODEL = "jev-1.14.0"
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,255}")


class JevProviderError(BackendError):
    def __init__(self, status: int):
        self.status = status
        category = {
            401: "authentication", 402: "billing", 403: "access denied",
            408: "timeout", 429: "rate limit",
        }.get(status, "provider" if 500 <= status < 600 else "HTTP")
        super().__init__(f"TypeSafe {category} error (HTTP {status})")


class JevResponseError(BackendError):
    """Malformed response received over a successful HTTP connection."""


class JevChoiceError(JevResponseError):
    """The returned choice does not belong to the requested domain."""

    def __init__(self, usage):
        super().__init__("invalid TypeSafe Choice response")
        self.usage = _token_counts(usage)


def _decode(data):
    try:
        if not isinstance(data, bytes) or len(data) > MAX_RESPONSE_BYTES:
            raise ValueError
        return _load_json(data)
    except (TypeError, ValueError, RecursionError):
        raise JevResponseError("invalid TypeSafe JSON response") from None


def _choices(payload, questions):
    answers = payload.get("answers")
    result = {}
    for qid, q in questions.items():
        answer = answers.get(qid) if isinstance(answers, dict) else None
        if (not isinstance(answer, dict) or answer.get("type") != "choice"
                or type(answer.get("choice")) is not str or answer["choice"] not in q["criteria"]):
            raise JevChoiceError(payload.get("usage"))
        result[qid] = answer["choice"]
    return result


def _count(usage, key):
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if type(value) is int and value >= 0 else None


def _token_counts(usage):
    return {name: _count(usage, name) for name in ("input_tokens", "output_tokens", "cached_tokens")}


def _confirmed(calls, field):
    values = [getattr(call, field) for call in calls if getattr(call, field) is not None]
    return sum(values) if values or not calls else None


class JevBackend:
    """Independent packet state per decision, with one shared bounded connection pool."""

    concurrent_decisions = True

    def __init__(self, model=DEFAULT_JEV_MODEL, *, transport=None, max_connections=4,
                 strategy="adaptive", bins=None, compact=True, keep_alive=True, max_requests=None,
                 cache_catalog=True, space=None, on_stage=None):
        key = require_api_key() if transport is None else transport_api_key()
        if type(model) is not str or not _MODEL_ID.fullmatch(model) or (key and key in model):
            raise ValueError("invalid TypeSafe model ID")
        if strategy not in ("sequential", "batch", "adaptive", "contextual-v1"):
            raise ValueError("invalid Jev strategy")
        if type(max_connections) is not int or not 1 <= max_connections <= 64:
            raise ValueError("max_connections must be between 1 and 64")
        if bins is not None and (type(bins) is not int or not 2 <= bins <= 65536):
            raise ValueError("bins must be between 2 and 65536")
        if max_requests is not None and (type(max_requests) is not int or max_requests < 1):
            raise ValueError("max_requests must be a positive integer")
        if any(type(x) is not bool for x in (compact, keep_alive, cache_catalog)):
            raise ValueError("expected boolean Jev settings")
        self._settings = dict(strategy=strategy, bins=bins, compact=compact, keep_alive=keep_alive,
                              max_connections=max_connections, max_requests=max_requests,
                              cache_catalog=cache_catalog)
        if space is not None:
            if not isinstance(space, PolicySpace) or bins is not None:
                raise ValueError("use PolicySpace without bins")
            self._settings["space"] = asdict(space)
        self._space = space
        self._on_stage = on_stage
        self._model = model
        self._key = key
        self._pool = JevTransport(max_connections, keep_alive=keep_alive) if transport is None else None
        self._transport = self._pool if transport is None else transport
        self._slots = BoundedSemaphore(max_connections)
        self._catalogs = CatalogCache()

    def identity(self):
        revision = self._model if re.fullmatch(r"jev-\d+\.\d+\.\d+", self._model) else None
        return BackendIdentity("typesafe", self._model, revision, self._settings.copy())

    def close(self):
        self._key = None
        if self._pool is not None:
            self._pool.close()

    def _send(self, body, deadline, dispatch):
        # A stuck DNS lookup retains its slot even after its caller times out.
        future = Future()
        queued = perf_counter()
        if not self._slots.acquire(timeout=_remaining(deadline)):
            raise TimeoutError

        def run(key):
            try:
                _remaining(deadline)
                dispatch(perf_counter() - queued)
                future.set_result(self._transport(body, key, deadline))
            except TimeoutError:
                future.set_exception(TimeoutError("TypeSafe decision deadline elapsed"))
            except JevHTTPError as error:
                future.set_exception(JevProviderError(error.status))
            except Exception:
                future.set_exception(BackendError("TypeSafe request failed"))
            finally:
                self._slots.release()

        try:
            key = self._key
            if key is None:
                raise BackendError("TypeSafe backend closed")
            _remaining(deadline)
            Thread(target=run, args=(key,), daemon=True).start()
        except BaseException:
            self._slots.release()
            raise
        return future.result(timeout=_remaining(deadline)), key

    def probe_choice(self, deadline: float, on_dispatch) -> tuple[str, dict[str, int | None]]:
        """Check a single System One choice independently of the simulation."""
        criteria = {"produce_food": "Produce food", "produce_wood": "Produce wood"}
        state = dict(population=100, grain=0, wood=100, available_actions=list(criteria))
        questions = {"decision": question(
            "Which action should be prioritized to address the food shortage?", criteria,
        )}
        body = encode(dict(model=self._model, state=encode(state), questions=questions)).encode()
        data, _ = self._send(body, deadline, on_dispatch)
        payload = _decode(data)
        choice = _choices(payload, questions)["decision"]
        return choice, _token_counts(payload.get("usage"))

    def decide_candidates(self, observation, context, *, on_reply=None):
        started = perf_counter()
        calls = []
        model = hit = None
        status = "error"

        def requests_left():
            limit = self._settings["max_requests"]
            return None if limit is None else limit - len(calls)

        def report(current):
            if on_reply is not None:
                on_reply(ModelReply(
                    "", current, perf_counter() - started, _confirmed(calls, "input_tokens"),
                    _confirmed(calls, "output_tokens"), model, len(calls), tuple(calls), hit,
                ))

        def ask(state, questions, strategy, depth, size):
            nonlocal model
            if requests_left() == 0:
                raise BackendError("TypeSafe request budget exhausted")
            start = perf_counter()
            if any(not 2 <= len(q["criteria"]) <= 255 for q in questions.values()):
                raise InvalidChoiceError("invalid TypeSafe Choice size")
            text = encode(state)
            body = encode(dict(model=self._model, state=text, questions=questions)).encode()
            if len(body) > 32 * 1024 * 1024:
                raise BackendError("TypeSafe request too large")
            encoded = perf_counter()

            def dispatch(wait):
                calls.append(CallMetrics(strategy, depth, size, len(questions), len(text.encode()),
                                         len(body), encoded - start, wait))
                report("pending")

            data, key = self._send(body, context.deadline, dispatch)
            received = perf_counter()
            calls[-1] = replace(calls[-1], transport_s=received - encoded - calls[-1].queue_s)
            payload = _decode(data)
            calls[-1] = replace(calls[-1], decode_s=perf_counter() - received,
                                **_token_counts(payload.get("usage")))
            name = payload.get("model")
            if type(name) is str and _MODEL_ID.fullmatch(name) and not (key and key in name):
                if model is not None and name != model:
                    model = None
                    raise BackendError("TypeSafe model changed during the decision")
                model = name
            # The next stage can outlive the caller while planning or waiting for a slot.
            report("pending")
            return _choices(payload, questions)

        try:
            _remaining(context.deadline)
            if context.decision_contract_version != DECISION_CONTRACT_VERSION:
                raise InvalidChoiceError("TypeSafe Jev requires decision contract V3")
            if self._settings["strategy"] == "contextual-v1":
                from ..strategies.contextual import jev_packet
                choice = jev_packet(observation, context, self._settings["bins"], self._space, ask)
                _remaining(context.deadline)
                status = "ok"
                return choice
            packet = policy_packet(observation, context, self._space)
            catalog, dynamic = None, observation
            if self._settings["compact"]:
                cache = self._catalogs if self._settings["cache_catalog"] else CatalogCache()
                catalog, dynamic, hit = cache.lookup(observation)
                if "building_types" not in observation:
                    hit = None
            choice = resolve_packet(packet, observation, context, catalog, dynamic,
                                    self._settings["strategy"], self._settings["bins"], ask, requests_left,
                                    self._space, self._on_stage)
            _remaining(context.deadline)
            status = "ok"
            return choice
        except TimeoutError:
            status = "timeout"
            raise
        finally:
            report(status)
