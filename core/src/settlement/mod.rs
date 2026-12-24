//! Settlement aggregate and its domain operations.
pub mod happiness;
mod model;
pub mod start;

pub(crate) use model::{
    AllocatedTurn, CaravanUsage, ConsumedTurn, PreparedTurn, ProducedTurn, offer_units,
};
pub use model::{
    BuildingCommandError, CaravanOrder, FoodRation, NeedRegistry, NeedTier, NeedsConfigError,
    Settlement, TradeCommandError, projects, turn_report,
};

pub use crate::application::commands::settlement::contract as decision;
pub use crate::application::queries::observation;
