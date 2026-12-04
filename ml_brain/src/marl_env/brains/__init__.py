"""Public Python entry points for the dual-role Rust bridge."""

from .agents import NationAgent, NationModelAgent, SettlementAgent, SettlementModelAgent
from .assignment import AssignmentPolicy
from .backends.base import BackendIdentity, ModelBackend, ModelReply, ModelRequest
from .contracts import (
    DecisionContext,
    NationChoice,
    NationObservation,
    SettlementChoice,
    SettlementObservation,
    TurnRequestV2,
    TurnResponseV2,
    TurnStateV2,
)
from .environment import (
    BridgeStartupError, DualRoleEnvironment, StepOutcomeUnknown, StepRejected, serialize_step_request,
)
from .orchestrator import EpisodeOrchestrator, EpisodeSummary

__all__ = [
    "AssignmentPolicy",
    "BackendIdentity",
    "BridgeStartupError",
    "DecisionContext",
    "DualRoleEnvironment",
    "EpisodeOrchestrator",
    "EpisodeSummary",
    "ModelBackend",
    "ModelReply",
    "ModelRequest",
    "NationAgent",
    "NationChoice",
    "NationModelAgent",
    "NationObservation",
    "SettlementAgent",
    "SettlementChoice",
    "SettlementModelAgent",
    "SettlementObservation",
    "StepOutcomeUnknown",
    "StepRejected",
    "TurnRequestV2",
    "TurnResponseV2",
    "TurnStateV2",
    "serialize_step_request",
]
