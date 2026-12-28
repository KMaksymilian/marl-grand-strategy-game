"""One exploration schedule and global category IDs over disjoint ART indices."""
from dataclasses import replace
from pathlib import Path

from . import checkpoint
from .art import Category, Config, Input, vector
from .model import Mode, TDFalcon

CONTEXTS = ("command", "storage", "workers", "recipe", "construction", "site", "trade", "other")
_WIDTH = len(CONTEXTS)
_LAYOUT = {"partition_version": 1, "contexts": list(CONTEXTS)}


class Partitioned(TDFalcon):
    """The prefix routes a query but contributes nothing to local ART matches."""

    def __init__(self, config: Config, mode: Mode = Mode.TRAIN):
        super().__init__(config, mode)
        local = replace(config, state_dim=config.state_dim - _WIDTH)
        self._banks = [TDFalcon(local) for _ in CONTEXTS]
        self._ids = [[] for _ in CONTEXTS]
        self._local_ids = []

    @staticmethod
    def _index(state: Input) -> int:
        prefix = vector(state[:_WIDTH], _WIDTH)
        if prefix.count(1.) != 1 or prefix.count(0.) != _WIDTH - 1:
            raise ValueError("expected one-hot decision context")
        return prefix.index(1.)

    def recognizes_state(self, state):
        return self._banks[self._index(state)].recognizes_state(state[_WIDTH:])

    def score_actions(self, state, legal_actions):
        return self._banks[self._index(state)].score_actions(state[_WIDTH:], legal_actions)

    def _lookup(self, state, action):
        k = self._index(state)
        s, a, i, rejected, q = self._banks[k]._lookup(state[_WIDTH:], action)
        return s, a, None if i is None else self._ids[k][i], rejected, q

    def inspect_action(self, state, action):
        k = self._index(state)
        i, sm, am, q = self._banks[k].inspect_action(state[_WIDTH:], action)
        return None if i is None else self._ids[k][i], sm, am, q

    def _learn_details(self, state, action, target):
        if self.mode != Mode.TRAIN:
            raise RuntimeError("evaluation is read-only")
        k = self._index(state)
        bank = self._banks[k]
        previous = bank._rejected
        i, q, updated = bank._learn_details(state[_WIDTH:], action, target)
        self._updates += 1
        if target is not None:
            self._error += abs(target - q)
        self._rejected += bank._rejected - previous
        # The global host mirror preserves creation order for logs and resume.
        # Only local rows enter the tensor indices.
        node = bank._nodes[-1 if i is None else i]
        dim = bank.config.state_dim
        prefix = tuple(state[:_WIDTH])
        full = Category(prefix + node.state[:dim] + tuple(1-x for x in prefix)
                        + node.state[dim:], node.action, node.value)
        if i is None:
            self._local_ids.append((k, len(self._ids[k])))
            self._ids[k].append(len(self._nodes))
            self._nodes.append(full)
            return None, q, updated
        index = self._ids[k][i]
        self._nodes[index] = full
        return index, q, updated

    def _write_values(self, values):
        local = {}
        for index, value in values.items():
            k, row = self._local_ids[index]
            local.setdefault(k, {})[row] = value
            node = self._nodes[index]
            self._nodes[index] = Category(node.state, node.action, value)
        for k, updates in local.items():
            self._banks[k]._write_values(updates)

    def get_metrics(self):
        metrics = super().get_metrics()
        metrics.update({f"categories_{name}": len(ids)
                        for name, ids in zip(CONTEXTS, self._ids, strict=True)})
        return metrics

    def _rebuild(self, source):
        dim = self.config.state_dim
        self._nodes = list(source._nodes)
        for index, node in enumerate(self._nodes):
            k = self._index(node.state)
            if node.state[dim:dim+_WIDTH] != tuple(1-x for x in node.state[:_WIDTH]):
                raise ValueError("corrupt context prefix")
            local = node.state[_WIDTH:dim] + node.state[dim+_WIDTH:]
            self._banks[k]._nodes.append(Category(local, node.action, node.value))
            self._local_ids.append((k, len(self._ids[k])))
            self._ids[k].append(index)
        self._updates, self._error = source._updates, source._error

    def fine_tune(self, config: Config):
        if (self.config.state_dim, self.config.action_dim) != (config.state_dim, config.action_dim):
            raise ValueError("incompatible dimensions")
        model = type(self)(config)
        model._rebuild(self)
        return model

    def save(self, path):
        checkpoint.save(self, Path(path), layout=_LAYOUT)

    @classmethod
    def load(cls, path, importing=False):
        _, source = checkpoint._restore(Path(path), importing=importing, layout=_LAYOUT)
        model = cls(source.config, source.mode)
        model._rebuild(source)
        model._rng.setstate(source._rng.getstate())
        model._choices, model._explored = source._choices, source._explored
        model._rejected = source._rejected
        return model
