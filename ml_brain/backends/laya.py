"""Laya, a non-autoregressive decision encoder, in place of the hosted Jev, behind the same planner.

Laya (Convai Innovations, Apache-2.0; "From Laya to Vega", Preprints 2026,
doi:10.20944/preprints202611.0781.v1) is not a language model that writes an
answer: an encoder reads the state, the question and every option at once and
a decision head scores the options in one forward pass, with calibrated
probabilities. Its server ``laya-serve`` (``pip install "laya[serve]"``)
answers ``POST /v1/systemone`` in TypeSafe's System One format, so
``LayaTransport`` only forwards ``JevBackend``'s requests to it. The planner,
the compact observations, the discrete action space and the request budget
stay exactly those of the Jev runs; only the model differs.

The default reader is ``vega`` (vega-U, about 0.8B parameters, from the same
paper), which the authors recommend for zero-shot JSON states and which reads
up to 73,728 tokens whole. It is non-autoregressive as well: one pass over the
state and the options, a choice and its probabilities, no generated text. The
encoder checkpoints (``multilingual``: mmBERT-base, 322M, up to 8192 tokens;
``typed-decisions``: 1024 tokens) can be named instead; on the Jev demo
scenario they stopped at once or repeated one command. A state longer than a
checkpoint reads is cut by the server, not refused; the reply says so in
``usage.truncated`` and the transport counts such requests.

Start the server in its own virtual environment (PowerShell)::

    $env:LAYA_HOST="127.0.0.1"; $env:LAYA_DEVICE="cuda"; $env:LAYA_PRELOAD="1"
    $env:LAYA_VEGA_DEFAULT="1"; $env:LAYA_MODELS="vega"
    .\.venv\Scripts\laya-serve.exe

The server's limits are kept here: at most ``MAX_QUESTIONS`` questions per
request (more are sent in several requests) and ``MAX_OPTIONS`` options per
question (more are decided as a knockout among groups' winners).

The server is addressed as 127.0.0.1: on Windows "localhost" tries IPv6 first.
"""

from dataclasses import replace
import json
from http.client import HTTPConnection
import re

from .jev import JevBackend
from .jev_transport import JevHTTPError, _remaining
from .local_decision import DecisionModelError, planner_options

DEFAULT_CHECKPOINT = "vega"
DEFAULT_MODEL_ID = "vega-u"
MAX_QUESTIONS = 64
MAX_OPTIONS = 100
MAX_STATE_CHARS = 50_000
_PATH = "/v1/systemone"
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_USAGE = ("input_tokens", "output_tokens", "cached_tokens")


class LayaTransport:
    """Forward System One Choice requests to a local ``laya-serve``."""

    def __init__(self, *, checkpoint: str = DEFAULT_CHECKPOINT, model_id: str = DEFAULT_MODEL_ID,
                 host: str = "127.0.0.1", port: int = 8000, max_len: int = 8192) -> None:
        for name, value in (("checkpoint", checkpoint), ("host", host)):
            if not isinstance(value, str) or not value or any(char.isspace() for char in value):
                raise ValueError(f"{name} must be a name without spaces")
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("port must be a TCP port")
        if type(max_len) is not int or not 128 <= max_len <= 8192:
            raise ValueError("max_len must be an integer from 128 to 8192")
        self.checkpoint = checkpoint
        self.model_id = model_id
        self.host = host
        self.port = port
        self.max_len = max_len
        self.requests = 0
        self.truncated = 0

    def __call__(self, body: bytes, api_key: str, deadline: float) -> bytes:
        """Return the System One reply for every question of the request (the key is unused)."""
        request = json.loads(body)
        state = request["state"]
        if len(state) > MAX_STATE_CHARS:
            raise DecisionModelError("the state is longer than laya-serve accepts")
        usage = dict.fromkeys(_USAGE, 0)
        questions = request["questions"]
        answers = {}
        # Large questions go through a knockout; the others are asked together.
        large = {name: q for name, q in questions.items() if len(q["criteria"]) > MAX_OPTIONS}
        small = [(name, q) for name, q in questions.items() if name not in large]
        for start in range(0, len(small), MAX_QUESTIONS):
            answers.update(self._ask(state, dict(small[start:start + MAX_QUESTIONS]), usage, deadline))
        for name, question in large.items():
            answers[name] = self._knockout(state, question, usage, deadline)
        return json.dumps({"model": self.model_id, "answers": answers, "usage": usage}).encode()

    def _knockout(self, state, question, usage, deadline):
        """Decide among more options than the server takes: groups first, then their winners."""
        criteria = question["criteria"]
        keys = list(criteria)
        if len(keys) <= MAX_OPTIONS:
            return self._ask(state, {"q": question}, usage, deadline)["q"]
        groups = {
            f"g{index}": {**question, "criteria": {key: criteria[key] for key in keys[start:start + MAX_OPTIONS]}}
            for index, start in enumerate(range(0, len(keys), MAX_OPTIONS))
        }
        winners = {}
        for start in range(0, len(groups), MAX_QUESTIONS):
            chunk = dict(list(groups.items())[start:start + MAX_QUESTIONS])
            winners.update(self._ask(state, chunk, usage, deadline))
        finalists = {answer["choice"]: criteria[answer["choice"]] for answer in winners.values()}
        return self._knockout(state, {**question, "criteria": finalists}, usage, deadline)

    def _ask(self, state, questions, usage, deadline):
        """Send one request and keep only legal choices of the asked questions."""
        reply = self._post({"model": self.checkpoint, "state": state, "questions": questions,
                            "max_len": self.max_len}, deadline)
        self.requests += 1
        counts = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        for field in _USAGE:
            value = counts.get(field)
            if type(value) is int and value >= 0:
                usage[field] += value
        if counts.get("truncated"):
            self.truncated += 1
        received = reply.get("answers")
        if not isinstance(received, dict):
            raise DecisionModelError("the reply has no answers")
        answers = {}
        for name, question in questions.items():
            answer = received.get(name)
            if (not isinstance(answer, dict) or type(answer.get("choice")) is not str
                    or answer["choice"] not in question["criteria"]):
                raise DecisionModelError(f"no legal choice for question {name}")
            answers[name] = {"type": "choice", "choice": answer["choice"]}
            if isinstance(answer.get("probabilities"), dict):
                answers[name]["probabilities"] = answer["probabilities"]
        return answers

    def _post(self, payload: dict, deadline: float) -> dict:
        """Send one request and read its size-limited JSON reply before the deadline."""
        connection = HTTPConnection(self.host, self.port, timeout=_remaining(deadline))
        try:
            connection.request("POST", _PATH, body=json.dumps(payload).encode(), headers={
                "Content-Type": "application/json", "Accept": "application/json",
            })
            response = connection.getresponse()
            data = response.read(_MAX_RESPONSE_BYTES + 1)
            if response.status != 200:
                raise JevHTTPError(response.status)
            if len(data) > _MAX_RESPONSE_BYTES:
                raise DecisionModelError("the reply is too large")
            reply = json.loads(data)
            if not isinstance(reply, dict):
                raise DecisionModelError("the reply is not a JSON object")
            return reply
        finally:
            connection.close()


class LayaBackend(JevBackend):
    """Jev's planner with a local Laya server answering its questions, one request at a time."""

    def __init__(self, *, checkpoint=DEFAULT_CHECKPOINT, model_id=DEFAULT_MODEL_ID, host="127.0.0.1",
                 port=8000, max_len=8192, **planner):
        if not isinstance(model_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,255}", model_id):
            raise ValueError("model_id must be a plain identifier such as vega-u")
        transport = LayaTransport(checkpoint=checkpoint, model_id=model_id, host=host, port=port,
                                  max_len=max_len)
        super().__init__(model_id, transport=transport, max_connections=1, **planner)
        self._laya = transport

    def identity(self):
        """Name the checkpoint, its reading length and the planner settings shared with Jev."""
        identity = super().identity()
        settings = {**identity.settings, "laya_checkpoint": self._laya.checkpoint,
                    "max_len": self._laya.max_len, "readout": "laya-serve-choice"}
        return replace(identity, provider="laya", model=self._laya.model_id, revision=None, settings=settings)


def build(options: dict) -> LayaBackend:
    """Create the backend from a run configuration's ``laya`` table."""
    return LayaBackend(**planner_options(options))
