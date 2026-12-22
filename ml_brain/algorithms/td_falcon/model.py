"""Online action enumeration and bounded TD updates."""
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from math import fsum
from pathlib import Path
from random import Random

from .art import Category, Config, Input, Vector, complement, number, search, unit, update, vector, winners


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


def bounded_q(predicted_q: float, target: float, alpha_td: float) -> float:
    q = unit(predicted_q)
    return unit(q + unit(alpha_td)*(unit(target)-q)*(1-q))


class TDFalcon:
    def __init__(self, config: Config, mode: Mode = Mode.TRAIN):
        self.config = config
        self._memory = None
        if config.backend != "python":
            from .tensor import Memory
            self._memory = Memory(config)
        self.mode = mode
        self._rng = Random(config.seed)
        self._nodes: list[Category] = []
        self._updates = self._rejected = self._choices = self._explored = 0
        self._error = 0.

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
        if self._memory is None:
            i, rejected = search(self._nodes, s, a, c)
        else:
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
        indices = (winners(self._nodes, s, actions, c) if self._memory is None else
                   (i for i, _ in self._memory.query(self._nodes, s, actions)))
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
        if self.mode != Mode.TRAIN:
            raise RuntimeError("evaluation is read-only")
        s, a, i, rejected, q = self._lookup(state, action)
        value = complement((bounded_q(q, target, self.config.alpha_td),))
        if i is None:
            # Fast commitment of the implicit all-ones node.
            self._nodes.append(Category(s, a, value))
        elif self._memory is not None:
            self._nodes[i] = self._memory.adapt(i, s, a, value)
        else:
            old = self._nodes[i]
            self._nodes[i] = Category(update(s, old.state, self.config.state_beta),
                                      update(a, old.action, self.config.action_beta), value)
        if self._memory is not None:
            row = len(self._nodes)-1 if i is None else i
            self._memory.write(row, [self._nodes[row]])
        self._updates += 1
        self._rejected += rejected
        self._error += abs(target-q)
        return i, q, value[0]

    def get_metrics(self) -> dict[str, float]:
        values = [node.value[0] for node in self._nodes]
        n = len(values)
        hits = self._updates - n
        return dict(categories=n, created=n, activations=hits, updates=self._updates,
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
