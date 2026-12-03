use super::{World, WorldError};
use crate::domain::economy::ResourceType;
use crate::domain::ids::{BuildingId, SettlementId};
use crate::domain::trade::offer::TradeOffer;

impl World {
    pub(crate) fn set_building_workers(
        &mut self,
        id: SettlementId,
        building: BuildingId,
        workers: u32,
    ) -> Result<(), WorldError> {
        self.settlement_mut(id)?
            .set_building_worker_count(building, workers)
            .map_err(WorldError::Building)
    }

    pub(crate) fn set_building_recipe(
        &mut self,
        id: SettlementId,
        building: BuildingId,
        recipe: &str,
    ) -> Result<(), WorldError> {
        self.settlement_mut(id)?
            .set_building_recipe(building, recipe)
            .map_err(WorldError::Building)
    }

    pub(crate) fn set_storage_order(
        &mut self,
        id: SettlementId,
        order: &[ResourceType],
    ) -> Result<(), WorldError> {
        self.settlement_mut(id)?
            .set_storage_order(order)
            .map_err(WorldError::StorageOrder)
    }

    pub(crate) fn publish_trade_offers(
        &mut self,
        id: SettlementId,
        offers: Vec<(ResourceType, TradeOffer)>,
    ) -> Result<(), WorldError> {
        self.settlement_mut(id)?
            .publish_trade_offers(offers)
            .map_err(WorldError::Trade)
    }

    pub(crate) fn clear_trade_offers(&mut self, id: SettlementId) -> Result<(), WorldError> {
        self.settlement_mut(id)?.clear_trade_offers();
        Ok(())
    }

    pub(crate) fn deposit_settlement_gold(
        &mut self,
        id: SettlementId,
        amount: u32,
    ) -> Result<u32, WorldError> {
        Ok(self.settlement_mut(id)?.deposit_gold(amount))
    }

    #[cfg(test)]
    pub(crate) fn deposit_settlement_material_for_test(
        &mut self,
        id: SettlementId,
        resource: ResourceType,
        amount: u32,
    ) {
        self.settlement_mut(id)
            .expect("registered settlement")
            .deposit(resource, amount);
    }
}
