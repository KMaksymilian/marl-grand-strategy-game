//! One atomic turn batch and role-specific observations for the dual-role bridge.

mod candidates;

use super::commands::settlement::contract::ActionKind;
use super::queries::observation::SettlementObservation;
use super::simulation::{
    DecisionOutcome, NationActionKind, NationDecision, NationDecisionOutcome, NationObservation,
    SettlementDecision, Simulation,
};
use crate::ids::{NationId, SettlementId};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

pub use candidates::{DecisionCandidates, DecisionContractConfig};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TurnRequest {
    /// Number of completed turns in the observation used to choose these decisions.
    pub turn: u64,
    /// At most one decision per nation. Omitted nations take no actions.
    pub nation_decisions: Vec<NationDecision>,
    /// At most one decision per settlement. Omitted settlements take no actions.
    pub settlement_decisions: Vec<SettlementDecision>,
}

#[derive(Debug, Serialize)]
pub struct TurnState {
    pub turn: u64,
    pub turn_limit: u64,
    pub episode_ended: bool,
    pub nation_observations: BTreeMap<NationId, NationObservation>,
    pub settlement_observations: BTreeMap<SettlementId, SettlementObservation>,
    pub nation_action_types: &'static [NationActionKind],
    pub settlement_action_types: &'static [ActionKind],
    #[serde(skip_serializing_if = "Option::is_none")]
    pub decision_contract: Option<DecisionCandidates>,
}

#[derive(Debug, Serialize)]
pub struct TurnResponse {
    pub state: TurnState,
    pub nation_decisions: Vec<NationDecisionOutcome>,
    pub settlement_decisions: Vec<DecisionOutcome>,
    pub lifecycle: Lifecycle,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Lifecycle {
    pub owner_changes: Vec<OwnerChange>,
    pub extinct_nation_ids: Vec<NationId>,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct OwnerChange {
    pub settlement_id: SettlementId,
    pub from_nation_id: NationId,
    pub to_nation_id: NationId,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TurnErrorCode {
    InvalidRequest,
    WrongSession,
    StaleTurn,
    EpisodeEnded,
    InvalidBatch,
    PreflightFailed,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct TurnError {
    pub code: TurnErrorCode,
    pub message: String,
    pub turn: Option<u64>,
}

impl TurnError {
    pub fn new(code: TurnErrorCode, message: impl Into<String>, turn: Option<u64>) -> Self {
        Self {
            code,
            message: message.into(),
            turn,
        }
    }
}

impl std::fmt::Display for TurnError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        self.message.fmt(formatter)
    }
}

impl std::error::Error for TurnError {}

pub fn observe(simulation: &Simulation, turn_limit: u64) -> TurnState {
    observe_with_contract(simulation, turn_limit, None)
}

pub fn observe_with_contract(
    simulation: &Simulation,
    turn_limit: u64,
    contract: Option<DecisionContractConfig>,
) -> TurnState {
    let turn = simulation.current_turn();
    let nation_observations = simulation.observe_all_nations();
    let settlement_observations = simulation.observe_all();
    let decision_contract = contract.map(|config| {
        DecisionCandidates::observe(
            config,
            simulation.world(),
            &settlement_observations,
            &nation_observations,
        )
    });
    TurnState {
        turn,
        turn_limit,
        episode_ended: turn >= turn_limit,
        nation_observations,
        settlement_observations,
        nation_action_types: &NationActionKind::ALL,
        settlement_action_types: &ActionKind::ALL,
        decision_contract,
    }
}

/// Validates the whole batch before running any phase. Domain rejections are
/// reported per action, alongside committed actions.
pub fn step(
    simulation: &mut Simulation,
    turn_limit: u64,
    request: TurnRequest,
) -> Result<TurnResponse, TurnError> {
    step_with_contract(simulation, turn_limit, request, None)
}

pub fn step_with_contract(
    simulation: &mut Simulation,
    turn_limit: u64,
    request: TurnRequest,
    contract: Option<DecisionContractConfig>,
) -> Result<TurnResponse, TurnError> {
    use TurnErrorCode::*;

    let turn = simulation.current_turn();
    let failure = |code, message| TurnError::new(code, message, Some(turn));
    if request.turn != turn {
        return Err(failure(
            StaleTurn,
            format!("expected observation for turn {turn}, got {}", request.turn),
        ));
    }
    if turn >= turn_limit {
        return Err(failure(
            EpisodeEnded,
            format!("episode ended at turn {turn} with limit {turn_limit}"),
        ));
    }
    if let Some(config) = contract {
        let limit = config.command_limit as usize;
        let overflow = request
            .nation_decisions
            .iter()
            .find(|decision| decision.actions.len() > limit)
            .map(|decision| {
                (
                    "nation",
                    decision.nation_id.to_string(),
                    decision.actions.len(),
                )
            })
            .or_else(|| {
                request
                    .settlement_decisions
                    .iter()
                    .find(|decision| decision.actions.len() > limit)
                    .map(|decision| {
                        (
                            "settlement",
                            decision.settlement_id.to_string(),
                            decision.actions.len(),
                        )
                    })
            });
        if let Some((role, actor, count)) = overflow {
            return Err(failure(
                InvalidBatch,
                format!("{role} {actor} submitted {count} commands with a limit of {limit}"),
            ));
        }
    }

    let world = simulation.world();
    validate_actors(
        "nation",
        request
            .nation_decisions
            .iter()
            .map(|decision| decision.nation_id),
        |id| world.nation(id).is_some(),
    )
    .and_then(|()| {
        validate_actors(
            "settlement",
            request
                .settlement_decisions
                .iter()
                .map(|decision| decision.settlement_id),
            |id| world.settlement(id).is_some(),
        )
    })
    .map_err(|message| failure(InvalidBatch, message))?;

    let opening_nations: Vec<_> = world.nations().iter().map(|nation| nation.id()).collect();
    let opening_owners: BTreeMap<_, _> = world
        .settlements()
        .map(|settlement| {
            let id = settlement.id();
            (
                id,
                world
                    .settlement_owner(id)
                    .expect("registered settlement has an owner"),
            )
        })
        .collect();
    let report = simulation
        .step_with_role_decisions(request.nation_decisions, request.settlement_decisions)
        .map_err(|error| failure(PreflightFailed, error.to_string()))?;
    let state = observe_with_contract(simulation, turn_limit, contract);
    let lifecycle = Lifecycle {
        owner_changes: state
            .settlement_observations
            .iter()
            .filter_map(|(&settlement_id, observation)| {
                let &from_nation_id = opening_owners.get(&settlement_id)?;
                let to_nation_id = observation.nation.nation_id;
                (from_nation_id != to_nation_id).then_some(OwnerChange {
                    settlement_id,
                    from_nation_id,
                    to_nation_id,
                })
            })
            .collect(),
        extinct_nation_ids: opening_nations
            .into_iter()
            .filter(|id| !state.nation_observations.contains_key(id))
            .collect(),
    };
    Ok(TurnResponse {
        state,
        nation_decisions: report.nation_decisions,
        settlement_decisions: report.decisions,
        lifecycle,
    })
}

fn validate_actors<Id: Copy + Ord + std::fmt::Display>(
    role: &str,
    ids: impl Iterator<Item = Id>,
    exists: impl Fn(Id) -> bool,
) -> Result<(), String> {
    let mut submitted = BTreeSet::new();
    for id in ids {
        if !exists(id) {
            return Err(format!("decision submitted for unknown {role} {id}"));
        }
        if !submitted.insert(id) {
            return Err(format!("more than one decision submitted for {role} {id}"));
        }
    }
    Ok(())
}
