//! Building registration, activity, utilization and productivity settings.
use super::super::{BuildingCommandError, Settlement};
use crate::buildings::Building;
use crate::buildings::productivity::BuildingProductivityCalculator;
use crate::ids::BuildingId;
use crate::world::map::Map;
use crate::world::pathfinding::{RouteCostQuery, map_route_costs, path_finder::PathFinder};

impl Settlement {
    pub fn add_building(
        &mut self,
        building: Building,
        map: &Map,
        finder: &mut PathFinder,
    ) -> Result<(), BuildingId> {
        self.add_building_with_route_costs(building, &mut map_route_costs(map, finder))
    }

    /// Registers a building and initializes its cached location productivity.
    pub fn add_building_with_route_costs(
        &mut self,
        building: Building,
        route_costs: &mut RouteCostQuery<'_>,
    ) -> Result<(), BuildingId> {
        self.building_manager
            .construct_building(building, route_costs)
    }

    pub fn set_building_load(
        &mut self,
        id: BuildingId,
        value: f32,
    ) -> Result<(), BuildingCommandError> {
        self.building_manager.set_load(id, value)
    }

    pub fn set_building_active(
        &mut self,
        id: BuildingId,
        active: bool,
    ) -> Result<(), BuildingCommandError> {
        self.building_manager.set_active(id, active)
    }

    /// Recomputes cached multipliers immediately; `None` restores full productivity.
    pub fn set_building_productivity_calculator(
        &mut self,
        calculator: Option<BuildingProductivityCalculator>,
        map: &Map,
        finder: &mut PathFinder,
    ) {
        self.set_building_productivity_calculator_with_route_costs(
            calculator,
            &mut map_route_costs(map, finder),
        );
    }

    /// Sets the calculator and immediately recomputes cached multipliers.
    pub fn set_building_productivity_calculator_with_route_costs(
        &mut self,
        calculator: Option<BuildingProductivityCalculator>,
        route_costs: &mut RouteCostQuery<'_>,
    ) {
        self.building_manager
            .set_productivity_calculator(calculator, route_costs);
    }
}
