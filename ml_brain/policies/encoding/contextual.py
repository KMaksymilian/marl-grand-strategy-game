"""Named decision features projected in stable order for TD-FALCON."""
from hashlib import sha256
import inspect
import json

from . import Encoder, Profile, _vector
from .. import context


class ContextEncoder(Encoder):
    version = "decision-context-v1"

    def __init__(self, sample, variant):
        if variant not in ("enriched", "contextual", "relative", "partitioned", "economic_v2"):
            raise ValueError("unknown representation")
        self.role, self.domains = sample.role, sample.domains
        self.profile = Profile()
        self.variant = variant
        if variant == "economic_v2":
            self.version = "economic-context-v2"
        self._last = None
        self._packet = {}
        view = self._view(sample)
        self.base_names = tuple(view["features"])
        self.dynamic_names = ()
        self.action_names = tuple(view["candidates"][0]["features"])
        self.state_dim, self.action_dim = len(self.base_names), len(self.action_names)

    def _view(self, state):
        if state.role != self.role or state.domains != self.domains:
            raise ValueError("incompatible actor schema")
        if self._last is not state:
            self._current = context.provide(state, enriched=self.variant == "enriched",
                                            relative=self.variant in ("relative", "partitioned"))
            if self.variant == "economic_v2":
                from .economic import extend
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

    def schema(self):
        schema = super().schema()
        schema.update(version=self.version, profile={"detail": self.variant},
                      contexts=list(context.CONTEXTS), relative=self.variant in ("relative", "partitioned"),
                      ratio="x/(x+y), 0/0=0", context_version=1,
                      projection=sha256((inspect.getsource(context)+inspect.getsource(ContextEncoder)).encode()).hexdigest())
        if self.variant == "economic_v2":
            from . import economic
            from .. import sites, trade
            source = "".join(inspect.getsource(module) for module in (economic, sites, trade))
            schema.update(context_version=2, forecast_version=1,
                          economic_projection=sha256(source.encode()).hexdigest())
        schema["id"] = sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
        return schema
