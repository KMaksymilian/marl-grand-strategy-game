"""Actor-local features for the sequential TD-FALCON core (before complement coding)."""

import json
from hashlib import blake2b
from math import isfinite, log1p

from .candidates import _IntegerOptions
from .numeric import Head, Selection, model_value
from .sequential import DecisionState

Vector = tuple[float, ...]
_MAX = 2**64 - 1


def _digest(value: object) -> Vector:
    data = json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    raw = blake2b(data.encode(), digest_size=16).digest()
    return tuple(int.from_bytes(raw[i:i+4], "big") / 0xffffffff for i in range(0, 16, 4))


def _count(value: int | float) -> float:
    if not 0 <= value <= _MAX or not isfinite(value):
        raise ValueError("expected a nonnegative count within u64")
    return log1p(value) / log1p(_MAX)


def _number(parameter, raw) -> float:
    value = model_value(parameter, raw)
    if isinstance(value, str):
        return 0.
    if parameter == "rate_bits":
        if not 0 <= value <= 1:
            raise ValueError("invalid tax rate")
        return float(value)
    magnitude = _count(abs(value))
    return .5 + (-.5 if value < 0 else .5) * magnitude


def _domain(head: Head):
    stage = head.stage
    options = stage.options
    if isinstance(options, (range, _IntegerOptions)):
        ranges = (options,) if isinstance(options, range) else options.ranges
        values = {"ranges": [(r.start, r.stop, r.step) for r in ranges]}
    else:
        values = tuple(options)
    return stage.parameter, values, stage.slots, stage.levels


def _choice(selection: Selection):
    head = selection.head
    return head.stage.parameter, head.stage.options[head.local_index(selection.index)]


def _pending(state: DecisionState):
    if state.head.stage.parameter == "type":
        return ()
    prefix = []
    for selection in reversed(state.history):
        prefix.append(_choice(selection))
        if selection.head.stage.parameter == "type":
            break
    return tuple(reversed(prefix))


def _slot(index: int) -> Vector:
    if type(index) is not int or not 0 <= index <= _MAX:
        raise ValueError("invalid slot")
    return tuple(((index >> shift) & 65535) / 65535 for shift in (48, 32, 16, 0))


class Encoder:
    """Schema identity must accompany the model outside the core checkpoint."""

    version = "sequential-v1"
    state_dim = 20 + 6 * 4 + 32
    action_dim = 4 + 3 * 4 + 3

    def state(self, s: DecisionState) -> Vector:
        obs = json.loads(s.observation)
        stock = obs.get("stock", obs.get("inventory", {}).get("stored", {}))
        stage = s.head.stage
        workforce = obs.get("workforce", {})
        commands = [json.loads(command) for command in s.commands]
        history = [(_choice(h), h.index, _domain(h.head)) for h in s.history]
        # Give order enough weight in the mean L1 distance used by Fusion ART.
        fingerprint = _digest(history)
        word = round(fingerprint[0] * 0xffffffff)
        order = tuple(float((word >> bit) & 1) for bit in range(32))
        return (
            float(s.role == "nation"), _count(s.remaining_commands),
            float(s.remaining_turns is not None), _count(s.remaining_turns or 0),
            _count(obs.get("turn", 0)), _count(obs.get("treasury", obs.get("gold", 0))),
            _count(obs.get("population", 0)), _count(sum(stock.values())),
            _count(workforce.get("available", 0)), _count(workforce.get("requested", 0)),
            _count(sum(obs.get("needs_per_turn", {}).values())),
            _count(sum(c["type"] == "construct" for c in commands)),
            _count(sum(c["type"] == "order_caravan" for c in commands)),
            _count(sum(c["gold"] for c in commands if c["type"] == "subsidize")),
            _count(len(s.commands)), _count(len(history)), _count(len(stage.options)),
            float(len(stage.options) == 1), _number(stage.parameter, stage.options[0]),
            _number(stage.parameter, stage.options[-1]),
            *_digest((s.role, s.actor_id)), *_digest(obs), *_digest(s.candidates),
            *_digest(s.commands), *_digest(_domain(s.head)), *fingerprint, *order,
        )

    def _context(self, s: DecisionState) -> Vector:
        parameter = s.head.stage.parameter
        # Sites are offsets into the local territory.
        positions = None
        if parameter == "site":
            positions = [tile["position"] for tile in json.loads(s.observation)["territory"]]
        return (*_digest((s.role, parameter, positions)), *_digest(_pending(s)))

    def _action(self, s: DecisionState, index: int, context: Vector) -> Vector:
        stage = s.head.stage
        raw = stage.options[s.head.local_index(index)]
        return (
            *_slot(index), *context, *_digest(raw),
            float(stage.parameter == "type" and raw == "stop"),
            float(type(raw) is int), _number(stage.parameter, raw),
        )

    def action(self, s: DecisionState, index: int) -> Vector:
        return self._action(s, index, self._context(s))

    def legal(self, s: DecisionState) -> tuple[Vector, ...]:
        """Materialize bounded domains only. Never silently subsample a mask."""
        valid = s.head.valid_indices
        if len(valid) > 65536:
            raise ValueError("domain too large to materialize, use action(state, index)")
        context = self._context(s)
        return tuple(self._action(s, index, context) for index in valid)

    def resolve(self, s: DecisionState, vector: Vector) -> int:
        """Recover the original sparse index and verify the whole candidate."""
        if len(vector) != self.action_dim or not all(0 <= x <= 1 for x in vector):
            raise ValueError("invalid action vector")
        index = 0
        for limb in vector[:4]:
            index = (index << 16) | round(limb * 65535)
        if self.action(s, index) != tuple(vector):
            raise ValueError("candidate does not match the current decision")
        return index
