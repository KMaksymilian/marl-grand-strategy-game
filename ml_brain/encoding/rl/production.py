"""Compact economic projection for the one-settlement production curriculum."""
from hashlib import sha256
import json

from ml_brain.training import batch


class ProductionEncoder:
    def __init__(self, base):
        self.base = base
        self.stage = [i for i, k in enumerate(base.base_names) if k.startswith(("context.", "parameter.", "command."))]
        self.identity = [i for i, k in enumerate(base.action_names) if k.startswith(("command.", "parameter.", "category."))]
        self.relative = base.action_names.index("site.relative")
        self.action_names = tuple(base.action_names[i] for i in self.identity) + (
            "site.productivity", "quantity_fraction", "stop")
        self.state_dim = len(self.stage) + 4
        self.action_dim = len(self.action_names)

    def state(self, state):
        source = self.base.state(state)
        obs = json.loads(state.observation)
        buildings = [b for b in obs["buildings"] if b["active"]]
        return tuple(source[i] for i in self.stage) + (
            float(bool(state.commands)), float(bool(obs.get("projects"))), float(bool(buildings)),
            float(any(b["current_workers"] > 0 for b in buildings)))

    def action(self, state, index):
        source = self.base.action(state, index)
        parameter = state.head.stage.parameter
        options = state.head.stage.options
        value = options[state.head.local_index(index)]
        numeric = all(type(x) in (float, int) and x >= 0 for x in options)
        fraction = value / max(1, max(options)) if numeric and parameter not in (
            "site", "building_id", "project_id", "target_id") else 0.
        return tuple(source[i] for i in self.identity) + (
            source[self.relative] if parameter == "site" else 0.,
            fraction, float(parameter == "type" and value == "stop"))

    def legal(self, state):
        return tuple(self.action(state, index) for index in state.head.valid_indices)

    def select_index(self, model, state):
        return state.head.valid_indices[model.select_index(self.state(state), self.legal(state))]

    def schema(self):
        definition = dict(version="production-projection-v1", source=self.base.schema()["id"],
                          stage=self.stage, identity=self.identity, action_names=self.action_names,
                          state_extra=["packet_nonempty", "projects_present", "active_present", "staffed_present"])
        return dict(definition, id=sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest())


def encoder_for(plan, start, compact=False):
    base = batch.encoder_for(plan, start)
    return ProductionEncoder(base) if compact else base
