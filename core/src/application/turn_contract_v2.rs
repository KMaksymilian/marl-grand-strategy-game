//! One atomic turn batch and role-specific observations for the dual-role bridge.

use super::commands::settlement::contract::ActionKind;
use super::queries::observation::SettlementObservation;
use super::simulation::{
    DecisionOutcome, NationActionKind, NationDecision, NationDecisionOutcome, NationObservation,
    SettlementDecision, Simulation,
};
use crate::ids::{NationId, SettlementId};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

pub const TURN_CONTRACT_VERSION: u32 = 2;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct TurnRequestV2 {
    pub version: u32,
    pub turn: u64,
    pub nation_decisions: Vec<NationDecision>,
    pub settlement_decisions: Vec<SettlementDecision>,
}

#[derive(Debug, Serialize)]
pub struct TurnStateV2 {
    pub version: u32,
    pub turn: u64,
    pub turn_limit: u64,
    pub episode_ended: bool,
    pub nation_observations: BTreeMap<NationId, NationObservation>,
    pub settlement_observations: BTreeMap<SettlementId, SettlementObservation>,
    pub nation_action_types: &'static [NationActionKind],
    pub settlement_action_types: &'static [ActionKind],
}

#[derive(Debug, Serialize)]
pub struct TurnResponseV2 {
    pub state: TurnStateV2,
    pub nation_decisions: Vec<NationDecisionOutcome>,
    pub settlement_decisions: Vec<DecisionOutcome>,
    pub lifecycle: LifecycleV2,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct LifecycleV2 {
    pub owner_changes: Vec<OwnerChangeV2>,
    pub extinct_nation_ids: Vec<NationId>,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct OwnerChangeV2 {
    pub settlement_id: SettlementId,
    pub from_nation_id: NationId,
    pub to_nation_id: NationId,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TurnErrorCodeV2 {
    InvalidRequest,
    UnsupportedVersion,
    WrongSession,
    StaleTurn,
    EpisodeEnded,
    InvalidBatch,
    PreflightFailed,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct TurnErrorV2 {
    pub code: TurnErrorCodeV2,
    pub message: String,
    pub turn: Option<u64>,
}

impl TurnErrorV2 {
    pub fn new(code: TurnErrorCodeV2, message: impl Into<String>, turn: Option<u64>) -> Self {
        Self {
            code,
            message: message.into(),
            turn,
        }
    }
}

impl std::fmt::Display for TurnErrorV2 {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        self.message.fmt(formatter)
    }
}

impl std::error::Error for TurnErrorV2 {}

pub fn observe_v2(simulation: &Simulation, turn_limit: u64) -> TurnStateV2 {
    let turn = simulation.current_turn();
    TurnStateV2 {
        version: TURN_CONTRACT_VERSION,
        turn,
        turn_limit,
        episode_ended: turn >= turn_limit,
        nation_observations: simulation.observe_all_nations(),
        settlement_observations: simulation.observe_all(),
        nation_action_types: &NationActionKind::ALL,
        settlement_action_types: &ActionKind::ALL,
    }
}

/// Validates the whole batch before running any phase. Domain rejections are
/// reported per action, alongside committed actions.
pub fn step_v2(
    simulation: &mut Simulation,
    turn_limit: u64,
    request: TurnRequestV2,
) -> Result<TurnResponseV2, TurnErrorV2> {
    use TurnErrorCodeV2::*;

    let turn = simulation.current_turn();
    let failure = |code, message| TurnErrorV2::new(code, message, Some(turn));
    if request.version != TURN_CONTRACT_VERSION {
        return Err(failure(
            UnsupportedVersion,
            format!("unsupported turn contract version {}", request.version),
        ));
    }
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
    let state = observe_v2(simulation, turn_limit);
    let lifecycle = LifecycleV2 {
        owner_changes: state
            .settlement_observations
            .iter()
            .filter_map(|(&settlement_id, observation)| {
                let &from_nation_id = opening_owners.get(&settlement_id)?;
                let to_nation_id = observation.nation.nation_id;
                (from_nation_id != to_nation_id).then_some(OwnerChangeV2 {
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
    Ok(TurnResponseV2 {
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
