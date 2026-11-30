//! Building registration, activity, utilization and productivity settings.
use super::super::{BuildingCommandError, Settlement};
use crate::domain::buildings::Building;
use crate::domain::buildings::definition::{BuildingBehavior, BuildingDefinition};
use crate::domain::buildings::productivity::BuildingProductivityCalculator;
use crate::domain::buildings::productivity::{ProductionModifierStrategy, TravelCostSource};
use crate::domain::economy::ResourceType;
use crate::domain::ids::BuildingId;
use crate::domain::spatial::{BuildingReference, ConstructionSpace};

impl Settlement {
    /// Adds a yield modifier source for this settlement's production turns.
    pub fn add_production_modifier_strategy(
        &mut self,
        strategy: impl ProductionModifierStrategy + 'static,
    ) {
        self.building_manager
            .add_production_modifier_strategy(strategy);
    }

    pub fn first_unknown_building_material(
        &self,
        definition: &BuildingDefinition,
    ) -> Option<ResourceType> {
        let recipes = definition
            .behaviors()
            .iter()
            .flat_map(|behavior| match behavior {
                BuildingBehavior::Production { inputs, outputs } => inputs.iter().chain(outputs),
                BuildingBehavior::StatModifier { .. } => [].iter().chain(&[]),
            });
        recipes
            .chain(
                definition
                    .recipes()
                    .iter()
                    .flat_map(|recipe| recipe.inputs.iter().chain(&recipe.outputs)),
            )
            .map(|(resource, _)| resource)
            .chain(definition.construction_cost().needed_resources.keys())
            .chain(definition.site_requirements().deposits())
            .filter(|resource| !self.knows_material(resource))
            .min()
            .cloned()
    }

    pub fn add_building(
        &mut self,
        building: Building,
        environment: &mut (impl ConstructionSpace + TravelCostSource),
    ) -> Result<(), BuildingCommandError> {
        let id = building.instance_id();
        let position = building.position();
        if self.building_manager.contains(id) {
            return Err(BuildingCommandError::DuplicateBuilding(id));
        }
        if let Some(resource) = self.first_unknown_building_material(building.definition()) {
            return Err(BuildingCommandError::UnknownMaterial(resource));
        }
        environment
            .evaluate_site(position, building.definition().site_requirements())
            .map_err(BuildingCommandError::Territory)?;
        environment
            .register_building(
                position,
                BuildingReference {
                    settlement_id: self.id(),
                    building_id: id,
                },
            )
            .map_err(BuildingCommandError::Territory)?;
        // The duplicate check above makes registration infallible under this exclusive borrow.
        self.building_manager
            .construct_building(building, environment)
            .expect("building ID was checked before spatial registration");
        Ok(())
    }

    /// Switches the selected recipe of an existing building; an invalid ID changes nothing.
    pub fn set_building_recipe(
        &mut self,
        building_id: BuildingId,
        recipe_id: &str,
    ) -> Result<(), BuildingCommandError> {
        let building = self
            .building_manager
            .get_mut(building_id)
            .ok_or(BuildingCommandError::MissingBuilding(building_id))?;
        if !building.select_recipe(recipe_id) {
            return Err(BuildingCommandError::UnknownRecipe {
                building_id,
                recipe_id: recipe_id.to_owned(),
            });
        }
        Ok(())
    }

    pub fn set_building_load(
        &mut self,
        id: BuildingId,
        value: f32,
    ) -> Result<(), BuildingCommandError> {
        self.building_manager
            .get_mut(id)
            .ok_or(BuildingCommandError::MissingBuilding(id))?
            .set_target_load(value)
            .map_err(|_| BuildingCommandError::InvalidLoad)
    }

    pub fn set_building_active(
        &mut self,
        id: BuildingId,
        active: bool,
    ) -> Result<(), BuildingCommandError> {
        self.building_manager
            .get_mut(id)
            .ok_or(BuildingCommandError::MissingBuilding(id))?
            .set_active(active);
        Ok(())
    }

    /// Requests an exact staff count for the next allocation.
    pub(crate) fn set_building_worker_count(
        &mut self,
        building_id: BuildingId,
        workers: u32,
    ) -> Result<(), BuildingCommandError> {
        let building = self
            .building_manager
            .get(building_id)
            .ok_or(BuildingCommandError::MissingBuilding(building_id))?;
        let max_workers = building.definition().max_workers();
        if workers > max_workers {
            return Err(BuildingCommandError::WorkersAboveCapacity {
                building_id,
                workers,
                max_workers,
            });
        }
        let load = Building::load_for_workers(workers, max_workers).ok_or(
            BuildingCommandError::UnsupportedWorkerCount {
                building_id,
                workers,
            },
        )?;
        if workers > building.requested_workers() {
            let requested = self
                .buildings()
                .filter(|other| other.instance_id() != building_id)
                .map(|other| u64::from(other.requested_workers()))
                .sum::<u64>()
                + u64::from(workers);
            let available = self.population();
            if requested > u64::from(available) {
                return Err(BuildingCommandError::InsufficientWorkers {
                    requested,
                    available,
                });
            }
        }
        self.set_building_staff(building_id, load)
    }

    /// Activates the building and sets its load in one step; on error nothing changes.
    pub fn set_building_staff(
        &mut self,
        id: BuildingId,
        load: f32,
    ) -> Result<(), BuildingCommandError> {
        let building = self
            .building_manager
            .get_mut(id)
            .ok_or(BuildingCommandError::MissingBuilding(id))?;
        building
            .set_target_load(load)
            .map_err(|_| BuildingCommandError::InvalidLoad)?;
        building.set_active(true);
        Ok(())
    }

    /// Recomputes cached multipliers immediately; `None` restores full productivity.
    pub fn set_building_productivity_calculator(
        &mut self,
        calculator: Option<BuildingProductivityCalculator>,
        source: &mut impl TravelCostSource,
    ) {
        let calculator = calculator.map(|calculator| {
            self.capital().map_or(calculator, |capital| {
                BuildingProductivityCalculator::new(capital, calculator.policy())
            })
        });
        self.building_manager
            .set_productivity_calculator(calculator, source);
    }
}
