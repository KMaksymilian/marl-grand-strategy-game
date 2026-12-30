"""Deterministic bindings from the current actor roster to configured agents."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ml_brain.connection.contracts import Role, TurnState


@dataclass(frozen=True)
class AgentBinding:
    role: Role
    entity_id: int
    agent_key: str
    policy_seed: int


@dataclass(frozen=True)
class AssignmentPolicy:
    nation: Mapping[int, str] = field(default_factory=dict)
    settlement: Mapping[int, str] = field(default_factory=dict)
    defaults: Mapping[Role, str] = field(default_factory=dict)

    @classmethod
    def from_config(cls, config: dict) -> "AssignmentPolicy":
        """Parse role defaults and explicit actor assignments, validating IDs and agent keys."""
        if not isinstance(config, dict) or config.keys() - {"nation", "settlement", "defaults"}:
            raise ValueError("assignment must contain nation, settlement or defaults tables")

        def actor_map(role: Role) -> dict[int, str]:
            """Convert the role's decimal actor IDs to integers and reject duplicate assignments."""
            section = config.get(role, {})
            if not isinstance(section, dict):
                raise ValueError(f"{role} assignment must be a table")
            actors = {}
            for key, agent in section.items():
                if not key.isascii() or not key.isdecimal():
                    raise ValueError(f"{role} assignment IDs must be decimal integers")
                actor = int(key)
                if actor in actors:
                    raise ValueError(f"duplicate {role} assignment for actor {actor}")
                actors[actor] = agent
            return actors

        defaults = config.get("defaults", {})
        if not isinstance(defaults, dict):
            raise ValueError("assignment defaults must be a table")
        nation, settlement = actor_map("nation"), actor_map("settlement")
        for entries in (nation, settlement, defaults):
            if any(not isinstance(agent, str) or not agent for agent in entries.values()):
                raise ValueError("assignment agent keys must be nonempty strings")
        return cls(nation, settlement, defaults)

    def __post_init__(self) -> None:
        """Validate role keys and actor IDs before freezing copies of the assignment mappings."""
        for role in ("nation", "settlement"):
            assignments = dict(getattr(self, role))
            for entity_id in assignments:
                if type(entity_id) is not int or not 0 <= entity_id < 2**32:
                    raise ValueError(f"{role} assignment IDs must be unsigned 32-bit integers")
            object.__setattr__(self, role, MappingProxyType(assignments))
        defaults = dict(self.defaults)
        if defaults.keys() - {"nation", "settlement"}:
            raise ValueError("assignment defaults must use the nation or settlement role")
        object.__setattr__(self, "defaults", MappingProxyType(defaults))

    def validate(self, nation_keys: set[str], settlement_keys: set[str]) -> None:
        """Reject assignments whose agent keys are unavailable for their role."""
        for role, configured, available in (
            ("nation", self.nation, nation_keys),
            ("settlement", self.settlement, settlement_keys),
        ):
            keys = set(configured.values())
            if role in self.defaults:
                keys.add(self.defaults[role])
            if keys - available:
                missing = ", ".join(sorted(keys - available))
                raise ValueError(f"{role} assignment refers to unavailable agents: {missing}")

    def resolve(self, state: TurnState, policy_seed: int) -> tuple[AgentBinding, ...]:
        """Resolve only actors present at opening, in role and ID order."""
        bindings = []
        for role, observations, configured in (
            ("nation", state.nation_observations, self.nation),
            ("settlement", state.settlement_observations, self.settlement),
        ):
            for entity_id in sorted(observations):
                key = configured.get(entity_id, self.defaults.get(role))
                if key is not None:
                    seed_key = json.dumps(
                        (policy_seed, role, entity_id, state.turn), separators=(",", ":")
                    ).encode("utf-8")
                    seed = int.from_bytes(hashlib.sha256(seed_key).digest()[:8], "big")
                    bindings.append(AgentBinding(role, entity_id, key, seed))
        return tuple(bindings)
