//! Settlement-local collections and demand/stock processing.
//! Shared resource primitives and allocation algorithms live in crate::economy.
mod buildings;
mod inventory;
mod population;

pub(super) use buildings::{BuildingManager, BuildingRequests};
pub(super) use inventory::SettlementInventoryManager;
pub(super) use population::PopulationManager;
pub use population::{ConsumptionResult, FoodRation, NeedRegistry, NeedTier, NeedsConfigError};
