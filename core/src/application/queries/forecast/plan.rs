//! Actor-local command projection. The claim ledger and settlement commands
//! are the same ones used for the real packet. No access to foreign market books.
use crate::application::commands::settlement::{
    ActionEffect, ActionError, SettlementAction, handler::Claims, input_validation::resolve_offers,
};
use crate::settlement::Settlement;
use crate::spatial::BuildingReference;
use crate::world::{
    World, settlement_environment::MapConstructionSpace, territory::TerritoryManager,
};

#[derive(Clone)]
pub(super) struct Plan {
    pub actor: Settlement,
    pub territory: TerritoryManager,
    claims: Claims,
}

impl Plan {
    pub fn new(world: &World, actor: &Settlement) -> Self {
        Self {
            actor: actor.clone(),
            territory: world.territory().clone(),
            claims: Claims::default(),
        }
    }

    pub fn apply(&mut self, world: &World, index: usize, action: &SettlementAction) -> bool {
        let Self {
            actor,
            territory,
            claims,
        } = self;
        claims
            .apply(index, action, || execute(world, actor, territory, action))
            .is_applied()
    }
}

// Only success and project IDs affect the projected packet. Detailed errors
// remain the responsibility of the authoritative dispatcher.
fn execute(
    world: &World,
    actor: &mut Settlement,
    territory: &mut TerritoryManager,
    action: &SettlementAction,
) -> Result<ActionEffect, ActionError> {
    use SettlementAction::*;
    let id = actor.id();
    let failed = || ActionError::ExecutionFailed;
    let mut space = MapConstructionSpace::new(world.map(), territory);
    Ok(match action {
        SetBuildingWorkers {
            building_id,
            workers,
        } => {
            actor
                .set_building_worker_count(*building_id, *workers)
                .map_err(|_| failed())?;
            ActionEffect::WorkersSet {
                building_id: *building_id,
                workers: *workers,
            }
        }
        SetBuildingRecipe {
            building_id,
            recipe_id,
        } => {
            actor
                .set_building_recipe(*building_id, recipe_id)
                .map_err(|_| failed())?;
            ActionEffect::BuildingRecipeSet {
                building_id: *building_id,
                recipe_id: recipe_id.clone(),
            }
        }
        SetStorageOrder { order } => {
            actor.set_storage_order(order).map_err(|_| failed())?;
            ActionEffect::StorageOrderSet
        }
        Construct {
            building_type,
            position,
        } => {
            world
                .validate_settlement_position(id, *position)
                .map_err(|_| failed())?;
            let project_id = actor.next_project_id().ok_or_else(failed)?;
            let def = world
                .building_catalog()
                .get_blueprint(building_type.as_str())
                .ok_or_else(failed)?;
            let cost = world.effective_construction_cost(id, &def);
            actor
                .queue_construction(project_id, *position, def, cost, &mut space)
                .map_err(|_| failed())?;
            ActionEffect::ProjectQueued { project_id }
        }
        Upgrade {
            building_id,
            building_type,
        } => {
            let project_id = actor.next_project_id().ok_or_else(failed)?;
            let def = world
                .building_catalog()
                .get_blueprint(building_type.as_str())
                .ok_or_else(failed)?;
            let target = actor
                .buildings()
                .find(|b| b.instance_id() == *building_id)
                .ok_or_else(failed)?;
            if target.definition().id() == def.id() {
                return Err(failed());
            }
            world
                .validate_settlement_position(id, target.position())
                .map_err(|_| failed())?;
            let cost = world.effective_construction_cost(id, &def);
            actor
                .queue_upgrade_with_space(project_id, *building_id, def, cost, &space)
                .map_err(|_| failed())?;
            ActionEffect::ProjectQueued { project_id }
        }
        CancelProject { project_id } => {
            actor
                .cancel_project(*project_id, &mut space)
                .map_err(|_| failed())?;
            ActionEffect::ProjectCanceled {
                project_id: *project_id,
            }
        }
        Demolish { building_id } => {
            let position = actor
                .buildings()
                .find(|b| b.instance_id() == *building_id)
                .ok_or_else(failed)?
                .position();
            territory
                .remove_building(
                    position,
                    BuildingReference {
                        settlement_id: id,
                        building_id: *building_id,
                    },
                )
                .map_err(|_| failed())?;
            actor
                .remove_demolished_building(*building_id)
                .map_err(|_| failed())?;
            ActionEffect::BuildingDemolished {
                building_id: *building_id,
            }
        }
        PublishMarketOffers { offers } => {
            actor
                .publish_trade_offers(
                    offers
                        .iter()
                        .map(|o| (o.resource.clone(), o.to_offer()))
                        .collect(),
                )
                .map_err(|_| failed())?;
            ActionEffect::MarketOffersPublished
        }
        ClearMarketOffers => {
            actor.clear_trade_offers();
            ActionEffect::MarketOffersCleared
        }
        OrderCaravan {
            receiver_id,
            offers,
        } => {
            if world.settlement(*receiver_id).is_none() || !world.trade_allowed(id, *receiver_id) {
                return Err(failed());
            }
            actor
                .order_caravan_with_usage(
                    *receiver_id,
                    resolve_offers(offers)?,
                    world.active_caravan_usage(id),
                )
                .map_err(|_| failed())?;
            ActionEffect::CaravanOrdered {
                receiver_id: *receiver_id,
            }
        }
    })
}
