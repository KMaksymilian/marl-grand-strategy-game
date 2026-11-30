use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum StatType {
    HousingCapacity,
    InventoryCapacity,
    TradeCapacity,
    // work in progress
}
