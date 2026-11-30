//! Versioned turn messages for a settlement policy runner.

use super::commands::settlement::contract::ActionKind;
use super::queries::observation::SettlementObservation;
use super::simulation::{DecisionOutcome, SettlementDecision, Simulation, SimulationError};
use crate::domain::ids::SettlementId;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

pub const TURN_CONTRACT_VERSION: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TurnRequestV1 {
    pub version: u32,
    /// Number of completed turns in the observation used to choose these decisions.
    pub turn: u64,
    /// At most one decision per settlement. Omitted settlements take no actions.
    #[serde(default)]
    pub decisions: Vec<SettlementDecision>,
}

/// A batch for a trusted runner to split by settlement before invoking its policies.
#[derive(Debug, Serialize)]
pub struct TurnStateV1 {
    pub version: u32,
    pub turn: u64,
    pub turn_limit: u64,
    pub episode_ended: bool,
    /// All action types in the contract, independent of the current world state.
    pub action_types: &'static [ActionKind],
    pub observations: BTreeMap<SettlementId, SettlementObservation>,
}

#[derive(Debug, Serialize)]
pub struct TurnResponseV1 {
    /// State after the completed turn, including each settlement's local turn summary.
    pub state: TurnStateV1,
    /// Outcomes in simulation order. Each outcome is visible to the submitting settlement.
    pub decisions: Vec<DecisionOutcome>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum TurnContractError {
    UnsupportedVersion(u32),
    TurnMismatch { expected: u64, received: u64 },
    EpisodeEnded { turn: u64, turn_limit: u64 },
    UnknownSettlement(SettlementId),
    DuplicateSettlement(SettlementId),
    Simulation(SimulationError),
}

impl fmt::Display for TurnContractError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::UnsupportedVersion(version) => {
                write!(formatter, "unsupported turn contract version {version}")
            }
            Self::TurnMismatch { expected, received } => write!(
                formatter,
                "expected observation for turn {expected}, got {received}"
            ),
            Self::EpisodeEnded { turn, turn_limit } => write!(
                formatter,
                "episode ended at turn {turn} with limit {turn_limit}"
            ),
            Self::UnknownSettlement(id) => {
                write!(formatter, "decision submitted for unknown settlement {id}")
            }
            Self::DuplicateSettlement(id) => write!(
                formatter,
                "more than one decision submitted for settlement {id}"
            ),
            Self::Simulation(error) => error.fmt(formatter),
        }
    }
}

impl std::error::Error for TurnContractError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Simulation(error) => Some(error),
            _ => None,
        }
    }
}

pub fn observe(simulation: &Simulation, turn_limit: u64) -> TurnStateV1 {
    let turn = simulation.current_turn();
    TurnStateV1 {
        version: TURN_CONTRACT_VERSION,
        turn,
        turn_limit,
        episode_ended: turn >= turn_limit,
        action_types: &ActionKind::ALL,
        observations: simulation.observe_all(),
    }
}

/// Applies a full policy batch in one global turn. Protocol errors reject the entire batch.
/// Domain action errors are returned as outcomes, alongside successful actions.
pub fn step(
    simulation: &mut Simulation,
    turn_limit: u64,
    request: TurnRequestV1,
) -> Result<TurnResponseV1, TurnContractError> {
    if request.version != TURN_CONTRACT_VERSION {
        return Err(TurnContractError::UnsupportedVersion(request.version));
    }
    let turn = simulation.current_turn();
    if request.turn != turn {
        return Err(TurnContractError::TurnMismatch {
            expected: turn,
            received: request.turn,
        });
    }
    if turn >= turn_limit {
        return Err(TurnContractError::EpisodeEnded { turn, turn_limit });
    }
    let mut submitted = BTreeSet::new();
    for decision in &request.decisions {
        let id = decision.settlement_id;
        if simulation.settlement(id).is_err() {
            return Err(TurnContractError::UnknownSettlement(id));
        }
        if !submitted.insert(id) {
            return Err(TurnContractError::DuplicateSettlement(id));
        }
    }

    let report = simulation
        .step_with_decisions(request.decisions)
        .map_err(TurnContractError::Simulation)?;
    Ok(TurnResponseV1 {
        state: observe(simulation, turn_limit),
        decisions: report.decisions,
    })
}
