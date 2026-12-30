//! Settlement state, read-only views and construction.
//! Commands and turn processing are implemented on the same type in child modules.
mod commands;
mod economy;
mod passive_buildings;
pub mod projects;
mod trading;
mod turn;

pub use commands::TradeCommandError;
pub(crate) use commands::{CaravanUsage, offer_units};
pub use economy::{FoodRation, NeedRegistry, NeedTier, NeedsConfigError};
pub use trading::CaravanOrder;
pub use turn::report as turn_report;
pub(crate) use turn::{AllocatedTurn, ConsumedTurn, PreparedTurn, ProducedTurn};

use crate::buildings::Building;
use crate::buildings::productivity::BuildingProductivityCalculator;
use crate::economy::gold_inventory::GoldInventory;
use crate::economy::{ResourceCatalog, ResourceType};
use crate::ids::{BuildingId, SettlementId};
use crate::spatial::Position;
use crate::trade::book::TradeBook;
use economy::{BuildingManager, PopulationManager, SettlementInventoryManager};
use projects::Project;
use projects::ProjectManager;
use std::sync::Arc;
use trading::TradeManager;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BuildingCommandError {
    UnknownMaterial(ResourceType),
    DuplicateBuilding(BuildingId),
    Territory(crate::spatial::TerritoryError),
    MissingBuilding(BuildingId),
    UnknownRecipe {
        building_id: BuildingId,
        recipe_id: String,
    },
    WorkersAboveCapacity {
        building_id: BuildingId,
        workers: u32,
        max_workers: u32,
    },
    UnsupportedWorkerCount {
        building_id: BuildingId,
        workers: u32,
    },
    InsufficientWorkers {
        requested: u64,
        available: u32,
    },
    InvalidLoad,
    BuildingRule(crate::buildings::passive::BuildingRuleError),
}

/// Managers are implementation details; public views cannot mutate their collections.
/// ```compile_fail
/// use simulation_core::settlement::Settlement;
/// let mut settlement = Settlement::new(simulation_core::ids::SettlementId(1), 10, 1, std::sync::Arc::default());
/// settlement.project_manager.active_projects.clear();
/// ```
#[derive(Debug, Clone)]
pub struct Settlement {
    id: SettlementId,
    capital: Option<Position>,
    gold_inventory: GoldInventory,
    inventory_manager: SettlementInventoryManager,
    book: TradeBook,
    trade: TradeManager,
    building_manager: BuildingManager,
    population_manager: PopulationManager,
    last_needs_satisfaction: Option<f32>,
    project_manager: ProjectManager,
}

impl Settlement {
    pub(crate) fn production_strategies(
        &self,
    ) -> &[Arc<dyn crate::buildings::productivity::ProductionModifierStrategy>] {
        &self.building_manager.production_modifier_strategies
    }

    pub fn new(
        id: SettlementId,
        initial_capacity: u32,
        initial_population: u32,
        need_registry: Arc<NeedRegistry>,
    ) -> Self {
        Self::with_resource_catalog(
            id,
            initial_capacity,
            initial_population,
            need_registry,
            ResourceCatalog::standard(),
        )
    }

    pub fn with_resource_catalog(
        id: SettlementId,
        initial_capacity: u32,
        initial_population: u32,
        need_registry: Arc<NeedRegistry>,
        resources: &ResourceCatalog,
    ) -> Self {
        Self {
            id,
            capital: None,
            gold_inventory: GoldInventory::default(),
            inventory_manager: SettlementInventoryManager::new(initial_capacity, resources),
            book: TradeBook::default(),
            trade: TradeManager::default(),
            building_manager: BuildingManager::new(),
            population_manager: PopulationManager::new(initial_population, need_registry),
            last_needs_satisfaction: None,
            project_manager: ProjectManager::new(),
        }
    }

    pub(crate) fn last_needs_satisfaction(&self) -> Option<f32> {
        self.last_needs_satisfaction
    }

    pub fn id(&self) -> SettlementId {
        self.id
    }

    /// The map position assigned by World at registration.
    pub fn capital(&self) -> Option<Position> {
        self.capital
    }

    /// Registration accepts empty settlements, so no building cache needs updating.
    pub(crate) fn assign_capital(&mut self, capital: Position) {
        self.capital = Some(capital);
        self.building_manager.use_capital(capital);
    }

    pub fn population(&self) -> u32 {
        self.population_manager.population
    }

    /// Authoritative change from outside the settlement's economy: people
    /// recruited into the army leave (§10.2). Takes at most the whole
    /// population and returns how many left. The labour capacity follows at
    /// the next turn preparation.
    // Workers above the new population are the settlement's problem; its
    // allocation sees less labour from the next turn.
    pub(crate) fn remove_population(&mut self, people: u32) -> u32 {
        let removed = people.min(self.population_manager.population);
        self.population_manager.population -= removed;
        removed
    }

    /// Authoritative change: disbanded soldiers settle here (§10.2).
    pub(crate) fn add_population(&mut self, people: u32) {
        self.population_manager.population =
            self.population_manager.population.saturating_add(people);
    }

    /// Materials the population requests every turn at its current size.
    pub fn needs_per_turn(&self) -> std::collections::HashMap<ResourceType, u32> {
        self.population_manager.calculate_demand()
    }

    /// Materials the population would request under the given food ration.
    pub fn needs_per_turn_under(
        &self,
        ration: Option<&FoodRation>,
    ) -> std::collections::HashMap<ResourceType, u32> {
        self.population_manager.calculate_demand_under(ration)
    }

    /// Sets the food ration of the coming allocation and consumption.
    pub(crate) fn set_food_ration(&mut self, ration: Option<FoodRation>) {
        self.population_manager.set_ration(ration);
    }

    pub(crate) fn first_unknown_population_material(&self) -> Option<ResourceType> {
        self.population_manager
            .registry
            .materials()
            .filter(|resource| !self.knows_material(resource))
            .min()
            .cloned()
    }

    pub fn inventory(&self) -> &crate::economy::ResourceInventory {
        self.inventory_manager.stock()
    }

    pub fn pending_inventory(&self) -> &crate::economy::ResourceInventory {
        self.inventory_manager.pending()
    }

    pub fn buildings(&self) -> impl Iterator<Item = &Building> {
        self.building_manager.buildings()
    }

    pub fn active_projects(&self) -> &[Project] {
        self.project_manager.active_projects()
    }

    /// ID the simulation gives to this settlement's next project.
    /// It is above every ID used before, including completed and canceled projects.
    pub fn next_project_id(&self) -> Option<crate::ids::ProjectId> {
        self.project_manager.next_id()
    }

    pub fn building_productivity_calculator(&self) -> Option<BuildingProductivityCalculator> {
        self.building_manager.productivity_calculator()
    }

    pub fn storage_order(&self) -> &[ResourceType] {
        self.inventory_manager.storage_order()
    }
}
