//! World commands and military queries for passive buildings.
use super::{World, WorldError};
use crate::buildings::passive::BuildingUpgradeRule;
use crate::ids::{BuildingId, SettlementId};
use crate::military::WallDowngrade;
use crate::settlement::{BuildingCommandError, Settlement};
use crate::spatial::BuildingReference;

impl World {
    /// Removes a completed building and its bonuses without refunding materials.
    pub fn demolish_building(
        &mut self,
        settlement_id: SettlementId,
        building_id: BuildingId,
    ) -> Result<(), WorldError> {
        let settlement = self
            .settlements
            .get_mut(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        let position = settlement
            .buildings()
            .find(|building| building.instance_id() == building_id)
            .map(|building| building.position())
            .ok_or(WorldError::Building(BuildingCommandError::MissingBuilding(
                building_id,
            )))?;
        self.territory
            .remove_building(
                position,
                BuildingReference {
                    settlement_id,
                    building_id,
                },
            )
            .map_err(|error| WorldError::Building(BuildingCommandError::Territory(error)))?;
        settlement
            .remove_demolished_building(building_id)
            .expect("the building and its reference were just validated");
        Ok(())
    }

    /// Every fortification of the settlement loses one level (§11.5), in
    /// ascending building ID: it becomes the type its upgrade rule names
    /// (`upgrade = { from = ... }`), or is demolished without one. Upgrades
    /// of it in progress are cancelled.
    pub(crate) fn downgrade_fortifications(
        &mut self,
        settlement_id: SettlementId,
    ) -> Vec<WallDowngrade> {
        let Some(settlement) = self.settlement(settlement_id) else {
            return Vec::new();
        };
        let mut walls: Vec<_> = settlement
            .buildings()
            .filter(|building| building.definition().is_fortification())
            .map(|building| {
                let definition = building.definition();
                let previous = match &definition.passive_rules().upgrade {
                    BuildingUpgradeRule::From(previous) => Some(previous.clone()),
                    _ => None,
                };
                (building.instance_id(), definition.id().to_owned(), previous)
            })
            .collect();
        walls.sort_by_key(|(id, _, _)| *id);
        let mut downgrades = Vec::new();
        for (building_id, from, previous) in walls {
            let previous =
                previous.and_then(|previous| self.building_catalog.get_blueprint(&previous));
            let to = match previous {
                Some(previous) => {
                    let id = previous.id().to_owned();
                    self.settlements
                        .get_mut(settlement_id)
                        .expect("checked above")
                        .downgrade_building(building_id, previous)
                        .expect("a listed building");
                    Some(id)
                }
                None => {
                    self.demolish_building(settlement_id, building_id)
                        .expect("a listed building");
                    None
                }
            };
            downgrades.push(WallDowngrade {
                building_id,
                from,
                to,
            });
        }
        downgrades
    }

    /// Bonus to the defending garrison and army in this province.
    pub fn province_fortification_defense_basis_points(
        &self,
        province_id: usize,
    ) -> Result<u32, WorldError> {
        Ok(self
            .province_settlement(province_id)?
            .and_then(|id| self.settlement(id))
            .map_or(0, Settlement::fortification_defense_basis_points))
    }
}
