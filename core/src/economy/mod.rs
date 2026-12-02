//! Resource catalogue, stock, currency and allocation rules.
pub mod allocation;
pub mod gold_inventory;
pub mod inventory;
mod project_cost;
pub mod resources;
pub mod storage_order;

pub use inventory::{CapacityError, InventoryAddResult, ResourceInventory};
pub use project_cost::ProjectCost;
pub use resources::ResourceType;
