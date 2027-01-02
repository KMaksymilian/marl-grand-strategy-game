"""Compute only the channels retained by production-projection-v1."""
from functools import lru_cache
import json

from ml_brain.encoding import dynamic
from ml_brain.encoding.context import CONTEXTS, family
from ml_brain.policies.sites import describe


@lru_cache(maxsize=32)
def _observation(raw):
    return json.loads(raw)


def vectors(state):
    obs = _observation(state.observation)
    active = [b for b in obs["buildings"] if b["active"]]
    pending = dynamic._pending(state)
    command = pending.get("type")
    group = family(state)
    stage = tuple(dynamic._stage(state, command).values())
    features = tuple(float(group == k) for k in CONTEXTS) + stage + (
        float(bool(state.commands)), float(bool(obs.get("projects"))), float(bool(active)),
        float(any(b["current_workers"] > 0 for b in active)))
    parameter = state.head.stage.parameter
    options = state.head.stage.options
    sites = {}
    if parameter == "site":
        groups = dict(state.construction_sites)
        kind = pending["building_type"]
        sites = describe(obs, kind, groups[kind], groups)
    quantified = parameter not in ("site", "building_id", "project_id", "target_id") and all(
        type(x) in (float, int) and x >= 0 for x in options)
    maximum = max(1, max(options)) if quantified else 1
    actions = []
    for value in options:
        action_stage = tuple(dynamic._stage(state, value).values()) if parameter == "type" else stage
        bits = {}
        vocab = dynamic.VOCAB.get(parameter)
        dynamic._bits(bits, "category", dynamic._code(vocab, value) if vocab is not None else 0, 6)
        actions.append(action_stage + tuple(bits.values()) + (
            sites[value]["relative"] if parameter == "site" else 0.,
            value / maximum if quantified else 0., float(parameter == "type" and value == "stop")))
    return features, tuple(actions)


class FrozenProjection:
    """A fixed model may reuse scores for bit-identical state and legal vectors."""
    def __init__(self, model):
        from ml_brain.algorithms.td_falcon import Mode
        if model.mode != Mode.EVAL:
            raise ValueError("fixed weights and eval mode required")
        self.model = model
        self.choose = lru_cache(maxsize=2048)(model.select_index)

    def select_index(self, model, state):
        if model is not self.model:
            raise ValueError("frozen cache belongs to another model")
        return state.head.valid_indices[self.choose(*vectors(state))]
