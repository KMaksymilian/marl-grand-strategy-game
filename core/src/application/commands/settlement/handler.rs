//! Applies each action to the current state before starting the next one.
use super::{
    ActionEffect, ActionError, ActionOutcome, ActionResult, CommandDispatch, DecisionOutcome,
    SettlementAction, SettlementDecision,
};
use crate::ids::{BuildingId, ProjectId};
use crate::spatial::Position;
use crate::world::WorldError;
use std::collections::HashMap;

/// Objects that successful actions may claim once within one decision.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Target {
    Tile(Position),
    Upgrade(BuildingId),
    Project(ProjectId),
    Workers(BuildingId),
    Demolition(BuildingId),
    Recipe(BuildingId),
    StorageOrder,
    Market,
}

impl Target {
    fn of(action: &SettlementAction) -> Option<Self> {
        Some(match action {
            SettlementAction::Construct { position, .. } => Self::Tile(*position),
            SettlementAction::Upgrade { building_id, .. } => Self::Upgrade(*building_id),
            SettlementAction::CancelProject { project_id } => Self::Project(*project_id),
            SettlementAction::SetBuildingWorkers { building_id, .. } => Self::Workers(*building_id),
            SettlementAction::SetBuildingRecipe { building_id, .. } => Self::Recipe(*building_id),
            SettlementAction::SetStorageOrder { .. } => Self::StorageOrder,
            SettlementAction::PublishMarketOffers { .. } | SettlementAction::ClearMarketOffers => {
                Self::Market
            }
            SettlementAction::OrderCaravan { .. } => return None,
            SettlementAction::Demolish { building_id } => Self::Demolition(*building_id),
        })
    }

    fn conflict(self, claimed: &HashMap<Self, usize>) -> Option<usize> {
        let existing = claimed.get(&self).copied();
        if existing.is_some() {
            return existing;
        }
        match self {
            Self::Upgrade(id) | Self::Workers(id) | Self::Recipe(id) => {
                claimed.get(&Self::Demolition(id)).copied()
            }
            Self::Demolition(id) => [Self::Upgrade(id), Self::Workers(id), Self::Recipe(id)]
                .iter()
                .filter_map(|target| claimed.get(target).copied())
                .min(),
            _ => None,
        }
    }
}

/// Rejected actions leave the world unchanged. A missing deciding settlement
/// rejects the entire decision before dispatch.
pub(crate) fn handle_decision(
    mut dispatch: CommandDispatch<'_>,
    decision: &SettlementDecision,
) -> Result<DecisionOutcome, WorldError> {
    let settlement_id = decision.settlement_id;
    dispatch.require_settlement(settlement_id)?;
    let mut claims = Claims::default();
    let results = decision
        .actions
        .iter()
        .enumerate()
        .map(|(index, action)| {
            claims.apply(index, action, || dispatch.execute(settlement_id, action))
        })
        .collect();
    Ok(DecisionOutcome {
        settlement_id,
        results,
    })
}

/// Reuse successful claims from the prefix when evaluating independent alternatives.
#[derive(Clone, Default)]
pub(crate) struct Claims {
    claimed: HashMap<Target, usize>,
    project_targets: HashMap<ProjectId, Target>,
}

impl Claims {
    pub(crate) fn apply(
        &mut self,
        index: usize,
        action: &SettlementAction,
        execute: impl FnOnce() -> Result<ActionEffect, ActionError>,
    ) -> ActionResult {
        let Self {
            claimed,
            project_targets,
        } = self;
        let target = Target::of(action);
        let outcome = match target.and_then(|target| target.conflict(claimed)) {
            Some(with_index) => ActionOutcome::Rejected {
                error: ActionError::Conflict { with_index },
            },
            None => match execute() {
                Ok(effect) => {
                    if let ActionEffect::ProjectCanceled { project_id } = effect
                        && let Some(released) = project_targets.remove(&project_id)
                    {
                        claimed.remove(&released);
                    }
                    if let Some(target) = target {
                        claimed.insert(target, index);
                        if let ActionEffect::ProjectQueued { project_id } = effect {
                            project_targets.insert(project_id, target);
                        }
                    }
                    ActionOutcome::Applied { effect }
                }
                Err(error) => ActionOutcome::Rejected { error },
            },
        };
        ActionResult {
            index,
            kind: action.kind(),
            outcome,
        }
    }
}
