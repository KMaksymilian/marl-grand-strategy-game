"""Public Python entry points for the dual-role Rust bridge."""

from .policies.agents import NationAgent, NationModelAgent, SettlementAgent, SettlementModelAgent
from .policies.assignment import AssignmentPolicy
from .policies.rl import MaskedAgent, NumericActionSpace, RLAgent, replay_trace
from .backends.base import BackendIdentity, ModelBackend, ModelReply, ModelRequest
from .contracts import (
    DecisionContext,
    NationChoice,
    NationObservation,
    SettlementChoice,
    SettlementObservation,
    TurnRequest,
    TurnResponse,
    TurnState,
)
from .environment import (
    BridgeError, BridgeStartupError, DualRoleEnvironment, StepOutcomeUnknown, StepRejected, serialize_step_request,
)
from .orchestrator import EpisodeOrchestrator, EpisodeSummary

__all__ = [
    "AssignmentPolicy",
    "BackendIdentity",
    "BridgeError",
    "BridgeStartupError",
    "DecisionContext",
    "DualRoleEnvironment",
    "EpisodeOrchestrator",
    "EpisodeSummary",
    "MaskedAgent",
    "ModelBackend",
    "ModelReply",
    "ModelRequest",
    "NationAgent",
    "NationChoice",
    "NationModelAgent",
    "NationObservation",
    "NumericActionSpace",
    "RLAgent",
    "SettlementAgent",
    "SettlementChoice",
    "SettlementModelAgent",
    "SettlementObservation",
    "StepOutcomeUnknown",
    "StepRejected",
    "TurnRequest",
    "TurnResponse",
    "TurnState",
    "replay_trace",
    "serialize_step_request",
]
