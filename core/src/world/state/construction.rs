//! World entry points validate province membership; settlements own project lifecycle.
use crate::ids::SettlementId;
use std::collections::HashMap;
use std::sync::Arc;

use super::{World, WorldError};
use crate::buildings::productivity::{BuildingProductivityCalculator, TravelCostEfficiencyPolicy};
use crate::buildings::{Building, definition::BuildingDefinition};
use crate::ids::{BuildingId, ProjectId};
use crate::settlement::projects::{ProjectCost, ProjectError, ProjectResult};
#[cfg(test)]
use crate::settlement::turn_report::TurnReport;
use crate::settlement::{BuildingCommandError, Settlement};
use crate::spatial::TerritoryError;
use crate::world::settlement_environment::{
    AStarTravelCosts, MapConstructionSpace, MapSettlementEnvironment,
};
use crate::world::{Position, pathfinding::path_finder::PathFinder};

pub(super) struct ConstructionCommutes {
    calculator: BuildingProductivityCalculator,
    tiles: HashMap<Position, f64>,
}

impl World {
    /// Cache only locations observed in this settlement's province. The directed
    /// A* cost depends on terrain and the local (settlement) capital, independent
    /// of national ownership or the level of a building occupying a tile.
    pub(crate) fn fill_construction_commutes<'a>(
        &self,
        settlement: &Settlement,
        sites: impl Iterator<Item = (Position, &'a mut Option<f64>)>,
    ) {
        let Some(calculator) = settlement.building_productivity_calculator() else {
            return;
        };
        let mut cache = self.construction_commutes.lock().expect("commute cache");
        let entry = cache
            .entry(settlement.id())
            .or_insert_with(|| ConstructionCommutes {
                calculator,
                tiles: HashMap::new(),
            });
        if entry.calculator != calculator {
            entry.calculator = calculator;
            entry.tiles.clear();
        }
        let mut finder = None;
        for (position, multiplier) in sites {
            *multiplier = Some(*entry.tiles.entry(position).or_insert_with(|| {
                let finder =
                    finder.get_or_insert_with(|| PathFinder::new(self.map.width, self.map.height));
                calculator.productivity_at(position, &mut AStarTravelCosts::new(&self.map, finder))
            }));
        }
    }

    pub(crate) fn configure_building_productivity(
        &mut self,
        settlement_id: SettlementId,
        capital: Position,
        policy: TravelCostEfficiencyPolicy,
        finder: &mut PathFinder,
    ) -> Result<(), WorldError> {
        let settlement = self
            .settlements
            .get_mut(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        settlement.set_building_productivity_calculator(
            Some(BuildingProductivityCalculator::new(capital, policy)),
            &mut AStarTravelCosts::new(&self.map, finder),
        );
        Ok(())
    }

    /// Read-only placement check for display and observations.
    pub(crate) fn validate_construction_site(
        &self,
        settlement_id: SettlementId,
        position: Position,
    ) -> Result<(), WorldError> {
        self.validate_settlement_position(settlement_id, position)?;
        self.map
            .validate_building_position(position)
            .and_then(|_| self.territory.validate_vacancy(position))
            .map_err(|error| WorldError::Project(ProjectError::Territory(error)))
    }

    /// Cancellation belongs to the settlement and also works after map edits.
    pub fn cancel_project(
        &mut self,
        settlement_id: SettlementId,
        project_id: ProjectId,
    ) -> Result<(), WorldError> {
        self.settlements
            .get_mut(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?
            .cancel_project(
                project_id,
                &mut MapConstructionSpace::new(&self.map, &mut self.territory),
            )
            .map_err(WorldError::Project)
    }

    pub fn queue_construction(
        &mut self,
        settlement_id: SettlementId,
        project_id: ProjectId,
        position: Position,
        definition: Arc<BuildingDefinition>,
        cost: ProjectCost,
    ) -> Result<(), WorldError> {
        self.validate_settlement_position(settlement_id, position)?;
        self.settlements
            .get_mut(settlement_id)
            .expect("settlement was validated")
            .queue_construction(
                project_id,
                position,
                definition,
                cost,
                &mut MapConstructionSpace::new(&self.map, &mut self.territory),
            )
            .map_err(construction_error)
    }

    pub fn add_building(
        &mut self,
        settlement_id: SettlementId,
        building: Building,
        finder: &mut PathFinder,
    ) -> Result<(), WorldError> {
        self.validate_settlement_position(settlement_id, building.position())?;
        self.settlements
            .get_mut(settlement_id)
            .expect("settlement was validated")
            .add_building(
                building,
                &mut MapSettlementEnvironment::new(&self.map, finder, &mut self.territory),
            )
            .map_err(|error| match error {
                BuildingCommandError::Territory(TerritoryError::TileDepositRequired {
                    position,
                    resource,
                }) => WorldError::RequiredDepositMissing { position, resource },
                other => WorldError::Building(other),
            })
    }

    pub fn queue_upgrade(
        &mut self,
        settlement_id: SettlementId,
        project_id: ProjectId,
        building_id: BuildingId,
        definition: Arc<BuildingDefinition>,
        cost: ProjectCost,
    ) -> Result<(), WorldError> {
        let settlement = self
            .settlement(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        let building = settlement
            .buildings()
            .find(|building| building.instance_id() == building_id)
            .ok_or(WorldError::Project(ProjectError::MissingBuilding(
                building_id,
            )))?;
        self.validate_settlement_position(settlement_id, building.position())?;
        self.settlements
            .get_mut(settlement_id)
            .expect("settlement was validated")
            .queue_upgrade_with_space(
                project_id,
                building_id,
                definition,
                cost,
                &MapConstructionSpace::new(&self.map, &mut self.territory),
            )
            .map_err(construction_error)
    }

    /// Advances one registered settlement in isolation for tests.
    #[cfg(test)]
    pub(crate) fn process_settlement_turn_for_test(
        &mut self,
        settlement_id: SettlementId,
        finder: &mut PathFinder,
    ) -> Result<TurnReport, WorldError> {
        self.validate_settlement_turn(settlement_id)?;
        let province = self
            .settlement_province(settlement_id)
            .expect("registered settlement");
        let mut visitors: Vec<_> = self
            .caravans
            .caravans_mut()
            .iter_mut()
            .filter(|caravan| {
                caravan.state() == crate::trade::caravan::CaravanState::Trading
                    && caravan.receiver_id == settlement_id
            })
            .collect();
        visitors.sort_by_key(|caravan| caravan.sender_id);
        Ok(self
            .settlements
            .get_mut(settlement_id)
            .expect("settlement was validated")
            .process_turn_for_test(
                &mut MapSettlementEnvironment::new(&self.map, finder, &mut self.territory)
                    .with_province(province),
                &mut visitors,
            ))
    }

    pub(crate) fn validate_settlement_turn(
        &self,
        settlement_id: SettlementId,
    ) -> Result<(), WorldError> {
        let settlement = self
            .settlement(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        // Map layers remain mutable for world generation. Check membership again
        // before spending resources if those layers were edited between turns.
        for project in settlement.active_projects() {
            match project.result() {
                ProjectResult::ConstructBuilding { position, .. } => {
                    self.validate_settlement_position(settlement_id, *position)?
                }
                ProjectResult::UpgradeBuilding {
                    target_instance_id, ..
                } => {
                    if let Some(building) = settlement
                        .buildings()
                        .find(|building| building.instance_id() == *target_instance_id)
                    {
                        self.validate_settlement_position(settlement_id, building.position())?;
                    }
                }
                ProjectResult::RecruitUnit { .. } => {}
            }
        }
        Ok(())
    }
}

fn construction_error(error: ProjectError) -> WorldError {
    match error {
        ProjectError::Territory(TerritoryError::TileDepositRequired { position, resource }) => {
            WorldError::RequiredDepositMissing { position, resource }
        }
        other => WorldError::Project(other),
    }
}

#[cfg(test)]
mod commute_tests {
    use super::*;
    use crate::application::queries::observation::TileObservation;
    use crate::application::queries::observe_settlement::observe_settlement;
    use crate::world::{Map, Province, terrain::area::Area};

    const LOCAL: SettlementId = SettlementId(1);
    const OTHER: SettlementId = SettlementId(2);

    fn at(x: i32) -> Position {
        Position { x, y: 0 }
    }

    fn tile(world: &World, settlement: SettlementId, x: i32) -> TileObservation {
        observe_settlement(world, settlement, 0, None)
            .unwrap()
            .territory
            .into_iter()
            .find(|tile| tile.position == at(x))
            .unwrap()
    }

    #[test]
    fn observed_commute_matches_buildings_and_updates_with_local_capital_and_terrain() {
        let land = Area::new(0.5, 0.5);
        let ocean = Area::new(0.0, 0.5);
        let mut world = World::new(
            Map::new(
                8,
                1,
                vec![land, land, land, land, ocean, land, land, land],
                vec![1, 1, 1, 1, 1, 1, 2, 3],
            ),
            vec![Province::new(1), Province::new(2), Province::new(3)],
        );
        world
            .add_settlement_at(1, at(0), Settlement::new(LOCAL, 100, 5, Arc::default()))
            .unwrap();
        world
            .add_settlement_at(2, at(6), Settlement::new(OTHER, 100, 5, Arc::default()))
            .unwrap();
        let former_owner = world.settlement_owner(LOCAL).unwrap();
        let successor = SettlementId(3);
        world
            .add_settlement_to_nation(
                former_owner,
                3,
                Settlement::new(successor, 100, 5, Arc::default()),
            )
            .unwrap();
        assert_eq!(tile(&world, LOCAL, 2).commute_multiplier, None);

        let mut finder = PathFinder::new(8, 1);
        let policy = TravelCostEfficiencyPolicy::new(10, 30).unwrap();
        world
            .configure_building_productivity(LOCAL, at(0), policy, &mut finder)
            .unwrap();
        assert_eq!(tile(&world, LOCAL, 1).commute_multiplier, Some(1.0));
        assert_eq!(tile(&world, LOCAL, 2).commute_multiplier, Some(0.5));
        assert_eq!(tile(&world, LOCAL, 3).commute_multiplier, Some(0.0));
        assert_eq!(tile(&world, LOCAL, 4).commute_multiplier, None);
        assert_eq!(tile(&world, LOCAL, 5).commute_multiplier, Some(0.0));

        let observation = observe_settlement(&world, LOCAL, 0, None).unwrap();
        let mut old = serde_json::to_value(&observation.territory[3]).unwrap();
        assert_eq!(old["commute_multiplier"], 0.0);
        old.as_object_mut().unwrap().remove("commute_multiplier");
        let old_tile: TileObservation = serde_json::from_value(old).unwrap();
        assert_eq!(old_tile.commute_multiplier, None);
        assert!(
            serde_json::to_value(old_tile)
                .unwrap()
                .get("commute_multiplier")
                .is_none()
        );

        let owner = world.settlement_owner(OTHER).unwrap();
        let transfer = world.transfer_settlement(LOCAL, owner).unwrap();
        assert_eq!(transfer.new_capital, Some(successor));
        assert_eq!(tile(&world, LOCAL, 2).commute_multiplier, Some(0.5));

        world.settlement_mut(LOCAL).unwrap().assign_capital(at(3));
        assert_eq!(tile(&world, LOCAL, 2).commute_multiplier, Some(1.0));
        assert_eq!(tile(&world, LOCAL, 5).commute_multiplier, Some(0.0));
        world.set_tile_terrain(at(4), land).unwrap();
        let before = tile(&world, LOCAL, 5).commute_multiplier;
        assert_eq!(before, Some(0.5));

        let definition = Arc::new(
            BuildingDefinition::new("test", "Test", 1, 1, Vec::new(), ProjectCost::default())
                .unwrap(),
        );
        world
            .add_building(
                LOCAL,
                Building::new(BuildingId(0), at(5), definition),
                &mut finder,
            )
            .unwrap();
        let completed = observe_settlement(&world, LOCAL, 0, None).unwrap();
        assert_eq!(Some(completed.buildings[0].location_productivity), before);
        assert_eq!(tile(&world, LOCAL, 5).commute_multiplier, None);

        world.set_tile_province(at(1), 2).unwrap();
        let local = observe_settlement(&world, LOCAL, 0, None).unwrap();
        assert!(local.territory.iter().all(|tile| tile.position != at(1)));
        world
            .configure_building_productivity(OTHER, at(6), policy, &mut finder)
            .unwrap();
        assert_eq!(tile(&world, OTHER, 1).commute_multiplier, Some(0.0));
    }
}
