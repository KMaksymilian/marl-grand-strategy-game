"""Nation-level SMDP goal policy over the public nation V3 observation only."""
from dataclasses import dataclass
from math import fsum
from random import Random
import json

from ..episodes.local_marl import GOALS
from ..episodes.marl import seed_for
from .td_encoding import _scale, _vector
from .td_falcon import Falcon, Learner

SCHEMA = "nation-goals-v1"
STATE_WIDTH = 14
ACTION_WIDTH = len(GOALS)


def encode_nation(nation, turn_limit, p0):
    """Use only the manager's own observation and episode metadata.

    Detailed settlement inventories, consumption reports and candidate actions
    are deliberately not arguments to this function.
    """
    towns = nation["settlements"]
    population = sum(t["population"] for t in towns)
    stock = nation["stock"]
    return _vector((
        1 - nation["turn"] / turn_limit, nation["tax_rate"], _scale(p0, 400),
        _scale(population, p0), _scale(len(towns), 4),
        _scale(nation["treasury"], 100000),
        _scale((nation["treasury"] + sum(t["gold"] for t in towns)) / max(1, population), 1000),
        _scale(stock.get("Wood", 0), 4000), _scale(stock.get("Bread", 0), 4000),
        _scale(sum(t["free_capacity"] for t in towns), 4000),
        _scale(nation["capital_loss_turns"], 5), _scale(nation["war_weariness"], 100),
        sum(bool(t["under_attack"]) for t in towns) / max(1, len(towns)),
        _scale(len(nation["other_nations"]), 4),
    ))


def encode_goal(goal):
    if goal not in GOALS:
        raise ValueError("unknown manager goal")
    return tuple(float(goal == g) for g in GOALS)


def smdp_target(rewards, future, *, gamma, terminal):
    """Normalized V1 return, using the *actual* option duration k."""
    rewards = tuple(rewards)
    if not rewards or not 0 <= gamma < 1 or any(not 0 <= r <= 1 for r in rewards):
        raise ValueError("invalid option return")
    continuation = 0. if terminal else max(future)
    if not 0 <= continuation <= 1:
        raise ValueError("invalid option bootstrap")
    return (1 - gamma) * fsum(gamma ** i * r for i, r in enumerate(rewards)) + gamma ** len(rewards) * continuation


@dataclass(frozen=True)
class ManagerTransition:
    nation_id: int
    state: tuple
    action: tuple
    q: float
    rewards: tuple
    following: tuple | None
    terminal: bool


class ManagerLearners:
    """One independent ART memory per nation slot, ephemeral frozen RNGs."""
    def __init__(self, settings, models=None):
        self.settings = settings
        self.models = dict(models or {})

    def _new(self, nid):
        s = self.settings
        return Learner(seed_for(s.seed, "manager-explore", nid), seed_for(s.seed, "manager-tie", nid),
                       Falcon(vigilance=s.vigilance, q_init=s.q_init, replace_value=True))

    def begin_episode(self, policy_seed, *, train):
        self.policy_seed, self.train = policy_seed, train
        self._transient, self._ties = {}, {}

    def _get(self, nid, *, preview=False):
        if nid in self.models:
            return self.models[nid]
        destination = self.models if self.train and not preview else self._transient
        if nid not in destination:
            destination[nid] = self._new(nid)
        return destination[nid]

    @staticmethod
    def _values(learner, state):
        return [learner.model.predict(state, encode_goal(g)) for g in GOALS]

    def choose(self, nid, nation, turn_limit, p0, *, preview=False):
        state = encode_nation(nation, turn_limit, p0)
        learner = self._get(nid, preview=preview)
        values = self._values(learner, state)
        cfg = self.settings
        epsilon = max(cfg.epsilon_end, cfg.epsilon_start -
                      (cfg.epsilon_start - cfg.epsilon_end) * learner.steps / cfg.decay)
        if preview:
            # A cutoff requires a following local view but not another executed
            # option. This greedy tie preview never consumes training RNGs.
            rng = Random(seed_for(self.policy_seed, "manager-preview", nid, nation["turn"]))
        elif self.train:
            rng = None
        else:
            if nid not in self._ties:
                self._ties[nid] = Random(seed_for(self.policy_seed, "manager-frozen", nid))
            rng = self._ties[nid]
        j = learner.choose(values, epsilon if self.train and not preview else 0., rng)
        return GOALS[j], state, encode_goal(GOALS[j]), values[j]

    def learn_batch(self, transitions):
        pending, stats = [], {}
        cfg = self.settings
        for transition in transitions:
            nid = transition.nation_id
            if nid in stats:
                raise ValueError("duplicate manager transition at a boundary")
            learner = self._get(nid)
            if (transition.following is None) != transition.terminal:
                raise ValueError("manager bootstrap must exist exactly at nonterminals")
            future = () if transition.terminal else self._values(learner, transition.following)
            target = smdp_target(transition.rewards, future, gamma=cfg.gamma, terminal=transition.terminal)
            delta = target - transition.q
            value = transition.q + cfg.alpha * delta * (1 - transition.q if cfg.bounded else 1.)
            stats[nid] = dict(q=transition.q, target=target, delta=delta)
            if self.train:
                pending.append((learner, transition, value))
        # All option targets at the same boundary precede model updates.
        for learner, transition, value in pending:
            if cfg.updates:
                learner.model.learn(transition.state, transition.action, value)
            learner.steps += 1
        return stats

    def dump(self):
        return dict(schema=SCHEMA, models=[dict(nation_id=nid, learner=m.dump())
                                         for nid, m in sorted(self.models.items())])

    @classmethod
    def load(cls, settings, data):
        if data["schema"] != SCHEMA:
            raise ValueError("incompatible manager feature schema")
        bank = cls(settings)
        for item in data["models"]:
            nid, saved = item["nation_id"], item["learner"]
            if type(nid) is not int or nid < 0 or nid in bank.models:
                raise ValueError("invalid or duplicate manager identity")
            template = bank._new(nid).model.config
            model = saved["model"]
            if json.dumps(model["config"], sort_keys=True) != json.dumps(template, sort_keys=True):
                raise ValueError("incompatible manager model configuration")
            weights, steps = model["weights"], saved["steps"]
            if type(steps) is not int or steps < len(weights) or (not settings.updates and weights):
                raise ValueError("incompatible manager learning history")
            if any(tuple(map(len, w)) != (2 * STATE_WIDTH, 2 * ACTION_WIDTH, 2) for w in weights):
                raise ValueError("incompatible manager category dimensions")
            bank.models[nid] = Learner.load(saved)
        return bank
