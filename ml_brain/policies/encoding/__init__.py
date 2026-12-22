"""Semantic projections of immutable packet states. One encoder per actor."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import inspect
import json

from .. import candidates, discretization, numeric, profiles, sequential
from ..sequential import DecisionState
from . import dynamic, observation


@dataclass(frozen=True)
class Profile:
    detail: str = "compact"
    resolution: int | None = None

    def __post_init__(self):
        if self.detail not in ("compact", "detailed"):
            raise ValueError("unknown semantic profile")
        if self.resolution is not None and (type(self.resolution) is not int
                                            or not 3 <= self.resolution <= 65536):
            raise ValueError("expected 3..65536 observation levels")


def quantize(value, levels):
    """Keep both endpoints exclusive and round interior magnitudes."""
    if levels is None or value in (0, 1):
        return value
    return max(1, min(levels - 2, round(value * (levels - 1)))) / (levels - 1)


def _vector(fields, names):
    if tuple(fields) != names:
        raise ValueError("feature schema drift")
    values = tuple(fields.values())
    if not all(0 <= v <= 1 for v in values):
        raise ValueError("feature outside unit interval")
    return values


class Encoder:
    version = "sequential-semantic-v2"

    def __init__(self, sample: DecisionState, profile=Profile()):
        self.profile = profile
        self.detailed = profile.detail == "detailed"
        self.role = sample.role
        self.domains = sample.domains
        self._key = None
        self.base_names = tuple(self._base(sample)[1])
        self.dynamic_names = tuple(self._dynamic(sample))
        self.action_names = tuple(self._action(sample, sample.head.valid_indices[0]))
        self.state_dim = len(self.base_names) + len(self.dynamic_names)
        self.action_dim = len(self.action_names)

    def _base(self, s):
        if s.role != self.role or s.domains != self.domains:
            raise ValueError("role or policy space differs from model schema")
        key = (s.actor_id, s.observation)
        if key != self._key:
            obs = json.loads(s.observation)
            fields = observation.features(s.role, obs, self.detailed)
            if self.profile.resolution:
                fields = {k: quantize(v, self.profile.resolution) if observation.quantizable(k) else v
                          for k, v in fields.items()}
            names = tuple(fields)
            self._cached = obs, names, _vector(fields, getattr(self, "base_names", names))
            self._key = key
        return self._cached

    def _dynamic(self, s):
        return dynamic.features(s, self._base(s)[0], self.detailed)

    def _action(self, s, index):
        return dynamic.action(s, self._base(s)[0], self.detailed, index)

    def state(self, s):
        base = self._base(s)[2]
        return base + _vector(self._dynamic(s), self.dynamic_names)

    def action(self, s, index):
        return _vector(self._action(s, index), self.action_names)

    def legal(self, s):
        valid = s.head.valid_indices
        if not 0 < len(valid) <= 65536:
            raise ValueError("expected bounded nonempty policy head")
        return tuple(self.action(s, i) for i in valid)

    def resolve(self, s, vector):
        matches = [i for i, v in zip(s.head.valid_indices, self.legal(s)) if v == tuple(vector)]
        if len(matches) != 1:
            raise ValueError("missing or ambiguous candidate, use select_index")
        return matches[0]

    def select_index(self, model, s):
        position = model.select_index(self.state(s), self.legal(s))
        return s.head.valid_indices[position]

    def max_q(self, model, s):
        return max(model.score_actions(self.state(s), self.legal(s)))

    def schema(self):
        # Conservative invalidation also catches normalization changes at fixed width.
        modules = (observation, dynamic, numeric, sequential, discretization, candidates, profiles)
        source = "".join(inspect.getsource(m) for m in modules) + inspect.getsource(Encoder)
        source += inspect.getsource(quantize)
        data = dict(version=self.version, role=self.role, profile=asdict(self.profile),
                    domains=asdict(self.domains) if self.domains else None,
                    state_dim=self.state_dim, action_dim=self.action_dim,
                    observation=list(self.base_names), dynamic=list(self.dynamic_names),
                    action=list(self.action_names),
                    normalization=dict(log_max=2**64 - 1, quantized_prefix="log.",
                                       endpoints_reserved=True, bounds=[0, 1]),
                    parameters=dynamic.PARAMETERS, categories={k: tuple(v) for k, v in dynamic.VOCAB.items()},
                    implementation=sha256(source.encode()).hexdigest())
        data["id"] = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        return data
