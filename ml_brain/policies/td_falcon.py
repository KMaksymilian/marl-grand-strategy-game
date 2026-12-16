"""Independent Fusion ART value memory. See docs/rl/science.md for adaptations."""
from math import isclose, isfinite
from random import Random

import numpy as np


def complement(x):
    values = np.asarray(x, dtype=float)
    if values.ndim != 1 or not values.size or not np.all((0 <= values) & (values <= 1)):
        raise ValueError("expected nonempty unit vector")
    return np.concatenate((values, 1 - values))


def td_update(q, reward, next_values, *, terminal, gamma=.95, alpha=.1, bounded=False):
    """Tan et al. (2008) V-C, adapted for dense rewards. Never bootstrap terminals."""
    future = 0. if terminal else max(next_values)
    if not (0 <= gamma < 1 and all(0 <= v <= 1 for v in (alpha, q, reward, future))):
        raise ValueError("invalid TD parameters or observation")
    target = (1 - gamma) * reward + gamma * future
    # Tan (2007) eq. 10 control with the same scaled immediate reward.
    return q + alpha * (target - q) * (1 - q if bounded else 1.)


class Falcon:
    def __init__(self, *, choice=(.001,) * 3, beta=(1.,) * 3, contribution=(.5, .5, 0.),
                 vigilance=(.9, .95, 0.), q_init=.5, replace_value=False):
        for param in (choice, beta, contribution, vigilance):
            if len(param) != 3 or not all(isfinite(x) for x in param):
                raise ValueError("expected three finite ART parameters")
        if (min(choice) <= 0 or not isclose(sum(contribution), 1.) or sum(contribution[:2]) <= 0
                or not all(0 <= x <= 1 for x in (*beta, *vigilance, *contribution, q_init))):
            raise ValueError("invalid ART configuration")
        self.config = dict(choice=choice, beta=beta, contribution=contribution,
                           vigilance=vigilance, q_init=q_init, replace_value=replace_value)
        self.weights = []
        self._matrices = ()

    def _index(self):
        self._matrices = tuple((w, w.sum(axis=1)) for w in map(np.stack, zip(*self.weights)))

    def search(self, s, a, q=None):
        channels = [complement(s), complement(a)]
        if q is not None:
            channels.append(complement([q]))
        if not self.weights:
            return None
        # Tan (2007) §2 eqs. 1–3. Fixed vigilance makes masking failed
        # categories equivalent to repeated reset and competition.
        scores = np.zeros(len(self.weights))
        eligible = np.ones(len(self.weights), dtype=bool)
        for k, x in enumerate(channels):
            w, norms = self._matrices[k]
            if len(x) != w.shape[1]:
                raise ValueError("incompatible feature schema")
            overlap = np.minimum(x, w).sum(axis=1)
            scores += self.config["contribution"][k] * overlap / (self.config["choice"][k] + norms)
            eligible &= overlap / x.sum() >= self.config["vigilance"][k]
        return int(np.argmax(np.where(eligible, scores, -np.inf))) if eligible.any() else None

    def read(self, index):
        if index is None:
            return self.config["q_init"]
        lo, inverse = self.weights[index][2]
        return float((lo + (1 - inverse)) / 2)

    def predict(self, s, a):
        return self.read(self.search(s, a))

    def learn(self, s, a, q):
        j = self.search(s, a, q)
        channels = (complement(s), complement(a), complement([q]))
        if j is None:
            self.weights.append(channels)
        else:
            # Fuzzy ART eq. 4 for prototypes. TD mode tracks the latest
            # value instead of retaining the historical min/max envelope.
            updated = []
            for k, (x, w, rate) in enumerate(zip(channels, self.weights[j], self.config["beta"])):
                match = x if k == 2 and self.config["replace_value"] else np.minimum(x, w)
                updated.append((1 - rate) * w + rate * match)
            self.weights[j] = tuple(updated)
        self._index()

    def dump(self):
        return dict(config=self.config, weights=[[x.tolist() for x in row] for row in self.weights])

    @classmethod
    def load(cls, data):
        model = cls(**data["config"])
        for row in data["weights"]:
            if len(row) != 3 or len(row[2]) != 2:
                raise ValueError("invalid category")
            model.weights.append(tuple(complement(x)[:len(x)] for x in row))
        model._index()
        return model


class Learner:
    """Independent model, exploration stream and tie stream per seat identity."""
    def __init__(self, seed, tie_seed, model=None):
        self.model = model or Falcon(replace_value=True)
        self.explore, self.ties = Random(seed), Random(tie_seed)
        self.steps = 0

    def choose(self, values, epsilon, frozen_rng=None):
        if frozen_rng is None and self.explore.random() < epsilon:
            return self.explore.randrange(len(values))
        best = max(values)
        return (frozen_rng or self.ties).choice([i for i, v in enumerate(values) if v == best])

    def dump(self):
        return dict(model=self.model.dump(), steps=self.steps,
                    explore=self.explore.getstate(), ties=self.ties.getstate())

    @classmethod
    def load(cls, data):
        learner = cls(0, 0, Falcon.load(data["model"]))
        learner.steps = data["steps"]
        for key in ("explore", "ties"):
            version, state, gaussian = data[key]
            getattr(learner, key).setstate((version, tuple(state), gaussian))
        return learner
