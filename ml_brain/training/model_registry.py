"""Single-coordinator ownership of long-lived TD-FALCON models."""
from copy import deepcopy
from dataclasses import dataclass

from ..algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.training.packet_lease import require_idle
from ml_brain.training.transitions import Actor


@dataclass(frozen=True)
class _Entry:
    role: str
    schema: str
    model: TDFalcon


class ModelRegistry:
    """The coordinator transfers exclusive access until release, never to workers directly."""

    def __init__(self):
        self._entries: dict[str, _Entry] = {}
        self._owners: dict[Actor, str] = {}

    def register(self, model_id: str, role: str, schema: str, model: TDFalcon) -> None:
        """Transfer ownership of a newly built or restored model to the registry."""
        if not model_id or not schema or role not in ("settlement", "nation"):
            raise ValueError("invalid model identity, role or schema")
        if model_id in self._entries or any(e.model is model for e in self._entries.values()):
            raise ValueError("model already registered")
        self._entries[model_id] = _Entry(role, schema, model)

    def create_new_model(self, model_id: str, role: str, schema: str, config: Config) -> None:
        self.register(model_id, role, schema, TDFalcon(config))

    def keys(self) -> list[str]:
        return sorted(self._entries)

    def model(self, model_id: str) -> TDFalcon:
        """Idle access for metrics and serialization only."""
        if model_id in self._owners.values():
            raise ValueError("model still bound")
        require_idle(self._entries[model_id].model)
        return self._entries[model_id].model

    def snapshot_model(self, model_id: str) -> TDFalcon:
        frozen = deepcopy(self.model(model_id))
        frozen.mode = Mode.EVAL
        return frozen

    def bind_actor(self, model_id: str, actor: Actor, schema: str) -> TDFalcon:
        model = self.model(model_id)
        entry = self._entries[model_id]
        if actor in self._owners or actor[0] != entry.role or schema != entry.schema:
            raise ValueError("occupied actor or incompatible role/schema")
        self._owners[actor] = model_id
        return model

    def release_actor(self, actor: Actor) -> None:
        model = self._entries[self._owners[actor]].model
        require_idle(model)
        del self._owners[actor]

    def reset_episode(self) -> None:
        if self._owners:
            raise ValueError("release all actors before resetting episode")
