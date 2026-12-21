"""A local open-weights decision model in place of the hosted Jev, behind the same planner.

``JevBackend`` asks its questions as one System One request: a state and named
Choice questions, each with keyed criteria. ``OllamaDecisionTransport`` answers
such a request with a decision model served by a local Ollama server, so the
planner, the compact observations, the discrete action space and the request
budget stay exactly those of the Jev runs; only the model differs.

The default model is SII-Decision-4B (Apache-2.0; arXiv 2610.03935), pulled
with ``ollama pull hf.co/mradermacher/SII-Decision-4B-Full-GGUF:Q8_0``. Its
decision readout follows the authors' reference implementation
(github.com/amazingljy1206/SII-Decision, ``sii_decision/prompts.py`` and
``infer.py``): one user message ``State / Question / Options`` with lettered
options ``(A) key: description``, the Qwen chat template without thinking, the
cue ``The correct answer is (`` and a softmax over the next-token logits of
the option letters.

Ollama returns at most 20 alternatives for the next token, so a question is
scored in groups of at most ``GROUP_SIZE`` options. A question with more
options is decided as a knockout: the best option of every group goes on to a
final round. Option letters missing among the returned alternatives count as
improbable. The quantized model was not part of the authors' evaluation.

The server is addressed as 127.0.0.1: on Windows "localhost" tries IPv6
first, which Ollama does not listen on, and adds about two seconds to every
question.
"""

from dataclasses import replace
import json
from http.client import HTTPConnection
from math import exp, isfinite
import re

from ..policies.space import PolicySpace
from .jev import JevBackend
from .jev_transport import JevHTTPError, _remaining

DEFAULT_MODEL = "hf.co/mradermacher/SII-Decision-4B-Full-GGUF:Q8_0"
DEFAULT_MODEL_ID = "sii-decision-4b-q8_0"
# Ollama's limit on returned alternatives is 20; fewer letters per group keep
# every letter likely to be among them next to other tokens such as spaces.
GROUP_SIZE = 16
_TOP_ALTERNATIVES = 20
_LABELS = tuple(chr(code) for code in range(ord("A"), ord("A") + GROUP_SIZE))
_CUE = "The correct answer is ("
_PATH = "/api/generate"
_MAX_RESPONSE_BYTES = 1024 * 1024


class DecisionModelError(ValueError):
    """The model's reply leaves no probability on any option of a question."""


def decision_prompt(state: str, instructions: str, options: dict[str, str]) -> str:
    """Render one question as SII-Decision's reference prompt, ending at the answer cue."""
    choices = "\n".join(
        f"({label}) {key}: {description}"
        for label, (key, description) in zip(_LABELS, options.items(), strict=False)
    )
    body = f"State:\n{state}\nQuestion: {instructions}\nOptions:\n{choices}".strip()
    # Qwen3.5's template with add_generation_prompt and enable_thinking=False.
    return (
        f"<|im_start|>user\n{body}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n{_CUE}"
    )


def option_probabilities(alternatives: list, keys: list[str]) -> dict[str, float]:
    """Normalize the letters' next-token probabilities over the asked options only."""
    weights = {}
    for alternative in alternatives:
        token = alternative.get("token") if isinstance(alternative, dict) else None
        logprob = alternative.get("logprob") if isinstance(alternative, dict) else None
        if type(token) is not str or type(logprob) not in (int, float) or not isfinite(logprob):
            continue
        label = token.strip()
        if label in _LABELS[:len(keys)] and label not in weights:
            weights[label] = exp(logprob)
    total = sum(weights.values())
    if total <= 0:
        raise DecisionModelError("no option letter among the model's next tokens")
    return {key: weights.get(label, 0.0) / total for label, key in zip(_LABELS, keys, strict=False)}


class OllamaDecisionTransport:
    """Answer System One Choice requests with a local decision model, one question at a time."""

    def __init__(self, *, model: str = DEFAULT_MODEL, model_id: str = DEFAULT_MODEL_ID,
                 host: str = "127.0.0.1", port: int = 11434, context_tokens: int = 8192) -> None:
        if not isinstance(model, str) or not model or any(char.isspace() for char in model):
            raise ValueError("an Ollama model name is required")
        if not isinstance(host, str) or not host or any(char.isspace() for char in host):
            raise ValueError("host must be a server name")
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("port must be a TCP port")
        if type(context_tokens) is not int or context_tokens < 512:
            raise ValueError("context_tokens must be an integer of at least 512")
        self.model = model
        self.model_id = model_id
        self.host = host
        self.port = port
        self.context_tokens = context_tokens

    def __call__(self, body: bytes, api_key: str, deadline: float) -> bytes:
        """Return the System One reply for every question of the request (the key is unused)."""
        request = json.loads(body)
        state = request["state"]
        usage = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
        answers = {}
        for name, question in request["questions"].items():
            options = dict(question["criteria"])
            choice, probabilities = self._decide(state, question["instructions"], options, usage, deadline)
            answers[name] = {"type": "choice", "choice": choice, "probabilities": probabilities}
        return json.dumps({"model": self.model_id, "answers": answers, "usage": usage}).encode()

    def _decide(self, state, instructions, options, usage, deadline):
        """Score small questions at once; decide larger ones group by group, then among the winners."""
        keys = list(options)
        if len(keys) <= GROUP_SIZE:
            probabilities = self._score(state, instructions, options, usage, deadline)
            return max(keys, key=lambda key: (probabilities[key], -keys.index(key))), probabilities
        finalists = {}
        for start in range(0, len(keys), GROUP_SIZE):
            group = {key: options[key] for key in keys[start:start + GROUP_SIZE]}
            winner, _ = self._decide(state, instructions, group, usage, deadline)
            finalists[winner] = options[winner]
        return self._decide(state, instructions, finalists, usage, deadline)

    def _score(self, state, instructions, options, usage, deadline):
        """Ask for the single next token after the cue and read the option letters' probabilities."""
        reply = self._post({
            "model": self.model,
            "prompt": decision_prompt(state, instructions, options),
            "raw": True,
            "stream": False,
            "logprobs": True,
            "top_logprobs": _TOP_ALTERNATIVES,
            "options": {"num_predict": 1, "temperature": 0, "num_ctx": self.context_tokens},
        }, deadline)
        for field, total in (("prompt_eval_count", "input_tokens"), ("eval_count", "output_tokens"),
                             ("prompt_eval_cached_count", "cached_tokens")):
            value = reply.get(field)
            if type(value) is int and value >= 0:
                usage[total] += value
        prompt_tokens = reply.get("prompt_eval_count")
        if type(prompt_tokens) is int and prompt_tokens >= self.context_tokens:
            raise DecisionModelError("the question does not fit the model's context")
        steps = reply.get("logprobs")
        if not isinstance(steps, list) or not steps or not isinstance(steps[0], dict):
            raise DecisionModelError("the reply has no token probabilities")
        return option_probabilities(steps[0].get("top_logprobs") or [], list(options))

    def _post(self, payload: dict, deadline: float) -> dict:
        """Send one generate request and read its size-limited JSON reply before the deadline."""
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
            return json.loads(data)
        finally:
            connection.close()


class LocalDecisionBackend(JevBackend):
    """Jev's planner with a local decision model answering its questions.

    One GPU runs one request at a time, so the backend allows a single
    connection; the actors of a turn queue for it.
    """

    def __init__(self, *, model=DEFAULT_MODEL, model_id=DEFAULT_MODEL_ID, host="127.0.0.1", port=11434,
                 context_tokens=8192, **planner):
        if not isinstance(model_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,255}", model_id):
            raise ValueError("model_id must be a plain identifier such as sii-decision-4b-q8_0")
        transport = OllamaDecisionTransport(
            model=model, model_id=model_id, host=host, port=port, context_tokens=context_tokens,
        )
        super().__init__(model_id, transport=transport, max_connections=1, **planner)
        self._local = transport

    def identity(self):
        """Name the local model, its server and the planner settings shared with Jev."""
        identity = super().identity()
        settings = {**identity.settings, "ollama_model": self._local.model,
                    "context_tokens": self._local.context_tokens, "readout": "sii-next-token-letters"}
        return replace(identity, provider="ollama", model=self._local.model_id, revision=None,
                       settings=settings)


def build(options: dict) -> LocalDecisionBackend:
    """Create the backend from a run configuration's ``local_decision`` table."""
    return LocalDecisionBackend(**planner_options(options))


def planner_options(options: dict) -> dict:
    """Return a backend table's options with its ``space`` table turned into a ``PolicySpace``."""
    options = dict(options)
    if "space" in options:
        # The same `space` table as a Jev backend's: TOML has no null, so "all" lifts top_k.
        space = dict(options["space"])
        if not set(space) <= set(PolicySpace.__dataclass_fields__):
            raise ValueError("space has an unknown setting")
        if space.get("version") != "discrete-v1":
            raise ValueError("specify space.version = 'discrete-v1'")
        if space.get("top_k") == "all":
            space["top_k"] = None
        options["space"] = PolicySpace(**space)
    return options
