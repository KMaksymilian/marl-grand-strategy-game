"""Online action enumeration and bounded TD updates."""
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from math import fsum
from pathlib import Path
from random import Random

from .art import Category, Config, Input, Vector, complement, number, unit, vector


class Mode(str, Enum):
    TRAIN = "train"
    EVAL = "eval"


@dataclass(frozen=True)
class Scale:
    bound: float

    def __post_init__(self):
        if number(self.bound) <= 0:
            raise ValueError("positive return bound required")

    def encode(self, raw: float) -> float:
        if abs(number(raw)) > self.bound:
            raise ValueError("return exceeds configured bound")
        return .5 + .5*(raw/self.bound)

    def decode(self, q: float) -> float:
        return (2*unit(q)-1)*self.bound


def _bounded_step(q: float, delta: float, alpha: float, weight: float) -> float:
    """Limit amplification to half the remaining distance, preserving single steps."""
    single = alpha * abs(delta)
    fraction = min(single * weight, max(.5, single), 1.)
    return max(0., min(1., q + fraction * (1.-q if delta >= 0 else -q)))


def bounded_q(predicted_q: float, target: float, alpha_td: float) -> float:
    q = unit(predicted_q)
    return _bounded_step(q, unit(target)-q, unit(alpha_td), 1.)


class TDFalcon:
    def __init__(self, config: Config, mode: Mode = Mode.TRAIN):
        self.config = config
        from .tensor import Memory
        self._memory = Memory(config)
        self.mode = mode
        self._rng = Random(config.seed)
        self._nodes: list[Category] = []
        self._updates = self._rejected = self._choices = self._explored = 0
        self._error = 0.
        self._capacity_rejections = 0

    @property
    def mode(self) -> Mode:
        return self._mode

    @mode.setter
    def mode(self, mode: Mode):
        self._mode = Mode(mode)

    @property
    def epsilon(self) -> float:
        if self.mode == Mode.EVAL:
            return 0.
        c = self.config
        t = min(1., self._choices/c.epsilon_steps)
        return (1-t)*c.epsilon_start + t*c.epsilon_end

    def _lookup(self, state: Input, action: Input):
        c = self.config
        s = complement(vector(state, c.state_dim))
        a = complement(vector(action, c.action_dim))
        i, rejected = self._memory.query(self._nodes, s, (a,), rank=True)[0]
        q = c.initial_q if i is None else self._nodes[i].value[0]
        return s, a, i, rejected, q

    def recognizes_state(self, state: Input) -> bool:
        """State vigilance alone, before action filtering or match tracking."""
        c = self.config
        s = complement(vector(state, c.state_dim))
        if c.state_vigilance == 1:
            return any(s == node.state for node in self._nodes)
        return any(fsum(map(min, s, node.state)) / c.state_dim >= c.state_vigilance
                   for node in self._nodes)

    def inspect_action(self, state: Input, action: Input) -> tuple[int | None, float | None, float | None, float]:
        """Return winner, state match, action match and prediction without mutation."""
        s, a, i, _, q = self._lookup(state, action)
        if i is None:
            return None, None, None, q
        node = self._nodes[i]
        return (i, fsum(map(min, s, node.state)) / self.config.state_dim,
                fsum(map(min, a, node.action)) / self.config.action_dim, q)

    def predict_q(self, state: Input, action: Input) -> float:
        return self._lookup(state, action)[-1]

    def score_actions(self, state: Input, legal_actions: Sequence[Input]) -> Vector:
        if not legal_actions:
            raise ValueError("no legal actions")
        c = self.config
        s = complement(vector(state, c.state_dim))
        actions = tuple(complement(vector(a, c.action_dim)) for a in legal_actions)
        indices = (i for i, _ in self._memory.query(self._nodes, s, actions))
        return tuple(c.initial_q if i is None else self._nodes[i].value[0]
                     for i in indices)

    def select_action(self, state: Input, legal_actions: Sequence[Input]) -> Vector:
        return tuple(legal_actions[self.select_index(state, legal_actions)])

    def select_index(self, state: Input, legal_actions: Sequence[Input]) -> int:
        scores = self.score_actions(state, legal_actions)
        index = scores.index(max(scores))
        if self.mode == Mode.TRAIN:
            if self._rng.random() < self.epsilon:
                index = self._rng.randrange(len(scores))
                self._explored += 1
            self._choices += 1
        return index

    def learn(self, state: Input, action: Input, target: float) -> float:
        return self.learn_details(state, action, target)[2]

    def learn_details(self, state: Input, action: Input, target: float) -> tuple[int | None, float, float]:
        """Return the prior winner and both predictions from the same lookup."""
        return self._learn_details(state, action, unit(target))

    def _learn_details(self, state, action, target):
        """A missing target commits the representation alone."""
        if self.mode != Mode.TRAIN:
            raise RuntimeError("evaluation is read-only")
        s, a, i, rejected, q = self._lookup(state, action)
        if i is None and len(self._nodes) == self.config.max_categories:
            # Keep established prototypes and their trace identities stable.
            self._capacity_rejections += 1
            self._rejected += rejected
            return None, q, q
        value = complement((q if target is None else bounded_q(q, target, self.config.alpha_td),))
        if i is None:
            # Fast commitment of the implicit all-ones node.
            self._nodes.append(Category(s, a, value))
        else:
            self._nodes[i] = self._memory.adapt(i, s, a, value)
        row = len(self._nodes)-1 if i is None else i
        self._memory.write(row, [self._nodes[row]])
        self._updates += 1
        self._rejected += rejected
        if target is not None:
            self._error += abs(target-q)
        return i, q, value[0]

    def correct_traces(self, pairs: Sequence[tuple[Input, Input, float]], delta_encoded: float,
                       *, adapt: bool = True) -> list[tuple[int | None, float, float]]:
        """Apply one frozen error. Only the last (current) pair learns a prototype.

        Return one (prior winner, before, after) per visit. Shared winners
        repeat their joint correction. An unmatched old visit has no effect.
        """
        if self.mode != Mode.TRAIN:
            raise RuntimeError("evaluation is read-only")
        delta = number(delta_encoded)
        if not pairs:
            raise ValueError("expected active traces")
        for _, _, strength in pairs:
            unit(strength)
        created = False
        if adapt:
            state, action, _ = pairs[-1]
            count = len(self._nodes)
            winner, _, _ = self._learn_details(state, action, None)
            created = len(self._nodes) > count
            current = len(self._nodes)-1 if created else winner
            # The legacy checkpoint counter assumes unit-bounded errors.
            if current is not None:
                self._error += min(1., abs(delta))

        history = pairs[:-1] if adapt else pairs
        c = self.config
        if (len(history) > 1 and self._memory.size
                and self._memory.device.type == "cuda" and not c.tracking):
            coded = [(complement(vector(s, c.state_dim)), complement(vector(a, c.action_dim)))
                     for s, a, _ in history]
            visits = list(self._memory.trace_winners(self._nodes, coded))
        else:
            visits = [self._lookup(s, a)[2] for s, a, _ in history]
        if adapt:
            visits.append(current)
        weights = {}
        for i, (_, _, strength) in zip(visits, pairs, strict=True):
            if i is not None:
                weights.setdefault(i, []).append(strength)

        changes = {None: (self.config.initial_q, self.config.initial_q)}
        if weights:
            values = self._memory.correct_values(list(weights), [fsum(w) for w in weights.values()], delta)
            for i, value in zip(weights, values, strict=True):
                node = self._nodes[i]
                changes[i] = node.value[0], value[0]
                self._nodes[i] = Category(node.state, node.action, tuple(value))
        return [(None if created and j == len(visits)-1 else i, *changes[i])
                for j, i in enumerate(visits)]

    def get_metrics(self) -> dict[str, float]:
        values = [node.value[0] for node in self._nodes]
        n = len(values)
        hits = self._updates - n
        return dict(categories=n, created=n, replacements=0, capacity_rejections=self._capacity_rejections, activations=hits, updates=self._updates,
                    resonance_rate=hits/max(1, self._updates), rejected=self._rejected,
                    mean_abs_td=self._error/max(1, self._updates),
                    min_q=min(values, default=self.config.initial_q),
                    max_q=max(values, default=self.config.initial_q),
                    mean_q=sum(values)/n if n else self.config.initial_q,
                    saturation_share=sum(min(q, 1-q) <= self.config.saturation
                                         for q in values)/max(1, n),
                    epsilon=self.epsilon, choices=self._choices, explored=self._explored,
                    exploration_share=self._explored/max(1, self._choices))

    def save(self, path: str | Path) -> None:
        from .checkpoint import save
        save(self, Path(path))

    @classmethod
    def load(cls, path: str | Path) -> "TDFalcon":
        from .checkpoint import load
        return load(Path(path))
