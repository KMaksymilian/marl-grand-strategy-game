"""Settlement-identity TD-FALCON memories; local V3 features only."""
from collections import Counter
from random import Random

from ..contracts import NationDecision
from ..episodes.local_marl import GOALS, GOAL_PERIOD, packet_key
from ..episodes.marl import seed_for
from . import td_encoding as semantic
from .numeric import ACTION_TYPES
from .plans import Faction, Plan
from .td_falcon import Falcon, Learner, td_update

SCHEMA = "settlement-semantic-v1"


def encode_state(decision):
    """Only the settlement observation and its own V3 action domains."""
    t = decision.observation
    r = t["last_turn"] or {}
    w = t["workforce"]
    s = semantic._scale
    values = [
        1 - t["turn"] / decision.turn_limit, t["nation"]["tax_rate"],
        t["nation"]["is_capital"], s(decision.p0, 100),
        s(t["population"], decision.p0), s(t["gold"] / max(1, t["population"]), 1000),
        s(len(t["buildings"]), 10), s(len(t["projects"]), 5),
        s(w["available"], 100), s(w["requested"], max(1, w["available"])),
        "happiness" in t, t.get("happiness", 0) / 100, bool(r),
        s(r.get("happiness", {}).get("demographics", {}).get("grew", 0), 40),
        s(r.get("happiness", {}).get("demographics", {}).get("emigrated", 0), 40),
    ]
    for good in semantic._GOODS:
        required = r.get("population_required", {}).get(good, 0)
        consumed = r.get("population_consumed", {}).get(good, 0)
        values.extend((s(t["inventory"]["stored"].get(good, 0), 4000),
                       s(t["needs_per_turn"].get(good, 0), 4000), bool(required),
                       min(1., consumed / max(1, required)),
                       s(r.get("produced", {}).get(good, 0), 4000)))
    building_counts = Counter(b["building_type"] for b in t["buildings"])
    values.extend(s(building_counts[k], 1) for k in semantic._BUILDINGS)
    available = decision.context.candidates.get("actions", {})
    values.extend(bool(decision.context.candidates.get("construct")) if k == "construct"
                  else k in available for k in ACTION_TYPES[1:])
    values.extend(decision.goal == goal for goal in GOALS)
    values.append(decision.remaining / GOAL_PERIOD)
    return semantic._vector(values)


STATE_WIDTH = 15 + len(semantic._GOODS) * 5 + len(semantic._BUILDINGS) + len(ACTION_TYPES) - 1 + len(GOALS) + 1
ACTION_WIDTH = 203  # semantic v1 action layout, including zeroed national features


def encode_action(decision, packet):
    """Reuse the settlement branch of the semantic encoder, no nation observation.

    The empty nation is never dereferenced by semantic.action: the synthetic
    plan has no nation commands and contains exactly this settlement packet.
    """
    if packet.settlement_id != decision.settlement_id:
        raise ValueError("foreign settlement packet")
    view = Faction({}, {decision.settlement_id: decision.observation}, (decision.context,),
                   decision.turn_limit, decision.p0)
    value = semantic.action(view, Plan(NationDecision(decision.owner, ()), (packet,)))
    if len(value) != ACTION_WIDTH:
        raise ValueError("settlement action width changed")
    return value


def score(model, decision):
    state = encode_state(decision)
    actions = [encode_action(decision, p) for p in decision.options]
    matches = [model.search(state, a) for a in actions]
    return state, actions, [model.read(i) for i in matches], matches.count(None)


class LocalLearners:
    """One memory per (settlement, owner, ownership epoch), no parameter sharing.

    Epoch zero identities persist across training episodes for corresponding
    settlement slots. A newly captured settlement gets an independent memory.
    Frozen evaluation uses ephemeral new memories and RNGs, never edits saved
    learner state. Targets for the whole turn are computed before any learning.
    """
    def __init__(self, settings, models=None):
        self.settings = settings
        self.models = dict(models or {})
        self._transient, self._ties, self._cache = {}, {}, {}

    def _new(self, key):
        s = self.settings
        return Learner(seed_for(s.seed, "local-explore", *key),
                       seed_for(s.seed, "local-tie", *key),
                       Falcon(vigilance=s.vigilance, q_init=s.q_init, replace_value=True))

    def begin_episode(self, policy_seed, *, train):
        self.policy_seed, self.train = policy_seed, train
        self._transient, self._ties, self._cache = {}, {}, {}

    def _get(self, key):
        if key in self.models:
            return self.models[key]
        dst = self.models if self.train else self._transient
        if key not in dst:
            dst[key] = self._new(key)
        return dst[key]

    def choose_batch(self, active):
        if self._cache:
            raise RuntimeError("previous local choices lack confirmed transitions")
        selected = {}
        for sid, d in sorted(active.items()):
            key = d.identity
            learner = self._get(key)
            if key not in self._ties:
                self._ties[key] = Random(seed_for(self.policy_seed, "local-frozen", *key))
            state, actions, values, unknown = score(learner.model, d)
            cfg = self.settings
            eps = max(cfg.epsilon_end, cfg.epsilon_start -
                      (cfg.epsilon_start - cfg.epsilon_end) * learner.steps / cfg.decay)
            j = learner.choose(values, eps if self.train else 0.,
                               None if self.train else self._ties[key])
            self._cache[sid] = (d.identity, packet_key(d.options[j]), state, actions[j], values[j],
                                dict(plans=len(values), unknown=unknown, q=values[j],
                                     delta=None, epsilon=eps if self.train else 0.))
            selected[sid] = d.options[j]
        return selected

    def learn_batch(self, transitions):
        if transitions.keys() != self._cache.keys():
            raise ValueError("expected exactly one confirmed transition per local choice")
        pending, stats = [], {}
        for sid, t in sorted(transitions.items()):
            key, selected, state, action, q, row = self._cache[sid]
            if key != t.opening.identity or selected != packet_key(t.action):
                raise ValueError("transition does not match local choice")
            learner = self._get(key)
            if self.train:
                value = None
                if self.settings.updates:
                    future = [] if t.terminated else score(learner.model, t.following)[2]
                    cfg = self.settings
                    target = td_update(q, t.info["reward"], future, terminal=t.terminated,
                                       gamma=cfg.gamma, alpha=1.)
                    row["delta"] = target - q
                    value = td_update(q, t.info["reward"], future, terminal=t.terminated,
                                      gamma=cfg.gamma, alpha=cfg.alpha, bounded=cfg.bounded)
                pending.append((learner, state, action, value))
            stats[sid] = row
        # A barrier across every local actor: no target observes an updated model.
        for learner, state, action, value in pending:
            if value is not None:
                learner.model.learn(state, action, value)
            learner.steps += 1
        for sid, t in transitions.items():
            learner = self._get(t.opening.identity)
            stats[sid].update(categories=len(learner.model.weights), steps=learner.steps)
        self._cache = {}
        return stats

    def dump(self):
        return dict(schema=SCHEMA, models=[dict(identity=list(key), learner=model.dump())
                                          for key, model in sorted(self.models.items())])

    @classmethod
    def load(cls, settings, data):
        if data["schema"] != SCHEMA:
            raise ValueError("incompatible local feature schema")
        models = {}
        for item in data["models"]:
            key = tuple(item["identity"])
            if len(key) != 3 or key in models or any(type(i) is not int or i < 0 for i in key):
                raise ValueError("invalid or duplicate local identity")
            learner = Learner.load(item["learner"])
            exemplar = cls(settings)._new(key)
            config = lambda m: {k: list(v) if isinstance(v, (list, tuple)) else v
                                for k, v in m.config.items()}
            if config(learner.model) != config(exemplar.model):
                raise ValueError("incompatible local model parameters")
            if type(learner.steps) is not int or learner.steps < len(learner.model.weights) or (
                    not settings.updates and learner.model.weights):
                raise ValueError("invalid local model steps or weights")
            if any(tuple(len(x) for x in row) != (2 * STATE_WIDTH, 2 * ACTION_WIDTH, 2)
                   for row in learner.model.weights):
                raise ValueError("incompatible local model feature dimensions")
            models[key] = learner
        return cls(settings, models)
