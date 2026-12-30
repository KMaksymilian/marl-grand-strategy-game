"""Economic settlement features for the sequential SARSA learner."""
from dataclasses import asdict
from hashlib import sha256
import json


def _vector(fields, names):
    if tuple(fields) != names:
        raise ValueError("feature schema drift")
    values = tuple(fields.values())
    if not all(0 <= v <= 1 for v in values):
        raise ValueError("feature outside unit interval")
    return values


class Encoder:
    version = "economic-context-v2"

    def __init__(self, sample):
        if sample.role != "settlement":
            raise ValueError("economic_v2 requires a settlement")
        self.role, self.domains = sample.role, sample.domains
        self._last = None
        self._packet = {}
        view = self._view(sample)
        self.base_names = tuple(view["features"])
        self.action_names = tuple(view["candidates"][0]["features"])
        self.state_dim, self.action_dim = len(self.base_names), len(self.action_names)

    def _view(self, state):
        from ml_brain.encoding.context import provide
        from ml_brain.encoding.rl.economic_v2.economic import extend

        if state.role != self.role or state.domains != self.domains:
            raise ValueError("incompatible actor schema")
        if self._last is not state:
            self._current = provide(state)
            extend(state, self._current)
            self._last = state
        return self._current

    def state(self, s):
        key = id(s)
        if key not in self._packet:
            if len(self._packet) >= 128:
                self._packet.clear()
            self._packet[key] = (s, _vector(self._view(s)["features"], self.base_names), {})
        return self._packet[key][1]

    def action(self, s, index):
        self.state(s)
        actions = self._packet[id(s)][2]
        if index not in actions:
            row = self._view(s)["candidates"][s.head.local_index(index)]
            actions[index] = _vector(row["features"], self.action_names)
        return actions[index]

    def legal(self, s):
        valid = s.head.valid_indices
        if not 0 < len(valid) <= 65536:
            raise ValueError("expected bounded nonempty policy head")
        return tuple(self.action(s, index) for index in valid)

    def select_index(self, model, s):
        position = model.select_index(self.state(s), self.legal(s))
        return s.head.valid_indices[position]

    def schema(self):
        from ml_brain.encoding.context import CONTEXTS
        from ml_brain.encoding.dynamic import PARAMETERS, VOCAB

        schema = dict(version=self.version, semantics_version=1, context_version=2, forecast_version=1,
                      role=self.role, profile={"detail": "economic_v2"},
                      observation=list(self.base_names), action=list(self.action_names),
                      state_dim=self.state_dim, action_dim=self.action_dim,
                      contexts=list(CONTEXTS), parameters=list(PARAMETERS),
                      categories={k: list(v) for k, v in VOCAB.items()},
                      ratio="x/(x+y), 0/0=0", signed="0.5+0.5*x/(1+abs(x))",
                      sites="cursor legal domains before top-k, dense productivity ranks",
                      domains=asdict(self.domains) if self.domains else None)
        schema["id"] = sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
        return schema
