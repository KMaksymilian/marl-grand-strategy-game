//! Resource catalogue, stock, currency and allocation rules.
pub mod allocation;
pub mod cost;
pub mod gold_inventory;
pub mod inventory;
pub(crate) mod rate;
mod resource_catalog;
pub mod resources;
pub mod storage_order;

pub use cost::ProjectCost;
pub use inventory::{CapacityError, InventoryAddResult, InventoryRejection, ResourceInventory};
pub use resource_catalog::{
    FoodClass, ResourceCatalog, ResourceCatalogError, ResourceCategory, ResourceDefinition,
};
pub use resources::{ResourceId, ResourceType};
