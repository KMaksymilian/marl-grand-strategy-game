//! Serializable results returned for commands after execution.
use super::contract::ActionKind;
use crate::domain::economy::{ResourceType, storage_order::StorageOrderError};
use crate::domain::ids::{BuildingId, BuildingTypeId, NationId, ProjectId, SettlementId};
use crate::domain::spatial::Position;
use serde::{Deserialize, Serialize};

/// Why one action of a decision was rejected. A rejected action changes nothing.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "reason", rename_all = "snake_case", deny_unknown_fields)]
pub enum ActionError {
    MarketCapacityExceeded,
    CaravanCapacityExceeded,
    BuildingRule {
        rule: crate::domain::buildings::passive::BuildingRuleError,
    },
    UnknownBuildingType {
        building_type: BuildingTypeId,
    },
    /// No building with this ID belongs to the settlement.
    UnknownBuilding {
        building_id: BuildingId,
    },
    /// No active project with this ID belongs to the settlement.
    UnknownProject {
        project_id: ProjectId,
    },
    /// Caravan receiver is not a registered settlement.
    UnknownSettlement {
        settlement_id: SettlementId,
    },
    /// Outside the map.
    InvalidPosition {
        position: Position,
    },
    /// On the map but not in the settlement's own province.
    OutsideOwnProvince {
        position: Position,
    },
    OceanTile {
        position: Position,
    },
    CoastRequired {
        position: Position,
    },
    ForbiddenBiome {
        position: Position,
    },
    ProvinceDepositRequired {
        position: Position,
        resource: ResourceType,
    },
    SiteRequirementNotMet {
        position: Position,
        fact: String,
    },
    RequiredDepositMissing {
        position: Position,
        resource: ResourceType,
    },
    /// A building or construction site already occupies the tile.
    TileOccupied {
        position: Position,
    },
    /// The building already has an active upgrade project.
    BuildingAlreadyUpgrading {
        building_id: BuildingId,
    },
    SameBuildingType {
        building_id: BuildingId,
    },
    UnknownRecipe {
        building_id: BuildingId,
        recipe_id: String,
    },
    WorkersAboveCapacity {
        building_id: BuildingId,
        workers: u32,
        max_workers: u32,
    },
    /// The requested staff of all buildings would exceed the population.
    InsufficientWorkers {
        requested: u64,
        available: u32,
    },
    /// Valid count that the building's load cannot express exactly.
    UnsupportedWorkerCount {
        building_id: BuildingId,
        workers: u32,
    },
    InvalidStorageOrder {
        error: StorageOrderError,
    },
    UnknownMaterial {
        resource: ResourceType,
    },
    LabourIsNotTradable,
    ZeroUnits {
        resource: ResourceType,
    },
    DuplicateOffer {
        resource: ResourceType,
    },
    /// A caravan order without offers.
    EmptyOrder,
    /// A caravan order that would carry neither goods nor gold (e.g. only
    /// purchases at price 0); the engine would skip it.
    NothingToCarry,
    TradeWithSelf,
    /// The receiver's nation (`nation_id`) is at war with this settlement's
    /// nation or under an embargo with it (§8.1).
    TradeBlocked {
        receiver_id: SettlementId,
        nation_id: NationId,
    },
    /// This settlement or the receiver is under attack: an enemy army stands
    /// in its province (§11.2).
    SettlementUnderAttack {
        settlement_id: SettlementId,
    },
    /// Not enough stock for this action at funding time: `available` is what is
    /// left after the market (funded first) and earlier caravan orders.
    InsufficientStock {
        resource: ResourceType,
        requested: u64,
        available: u32,
    },
    /// The full budget is larger than a settlement treasury can hold.
    GoldBudgetTooLarge,
    /// Not enough gold for this action at funding time: `available` is what is
    /// left after the market (funded first) and earlier caravan orders.
    InsufficientGold {
        requested: u64,
        available: u64,
    },
    ProjectIdsExhausted,
    /// An earlier successful action of this decision still claims this target.
    Conflict {
        with_index: usize,
    },
    /// An internal execution failure with no more specific action error.
    ExecutionFailed,
}

/// What an applied action changed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "effect", rename_all = "snake_case", deny_unknown_fields)]
pub enum ActionEffect {
    /// Construction or upgrade queued under a simulation-assigned ID.
    ProjectQueued {
        project_id: ProjectId,
    },
    ProjectCanceled {
        project_id: ProjectId,
    },
    BuildingDemolished {
        building_id: BuildingId,
    },
    /// The building is active and requests this staff from the next allocation on.
    WorkersSet {
        building_id: BuildingId,
        workers: u32,
    },
    BuildingRecipeSet {
        building_id: BuildingId,
        recipe_id: String,
    },
    StorageOrderSet,
    MarketOffersPublished,
    MarketOffersCleared,
    /// Stock and gold were reserved for a caravan to this receiver.
    CaravanOrdered {
        receiver_id: SettlementId,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case", deny_unknown_fields)]
pub enum ActionOutcome {
    Applied { effect: ActionEffect },
    Rejected { error: ActionError },
}

/// Result of one submitted action, identified by its position in the decision.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActionResult {
    pub index: usize,
    pub kind: ActionKind,
    pub outcome: ActionOutcome,
}

impl ActionResult {
    pub fn is_applied(&self) -> bool {
        matches!(self.outcome, ActionOutcome::Applied { .. })
    }
}

/// Results of one decision, one entry per action in submission order.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DecisionOutcome {
    pub settlement_id: SettlementId,
    pub results: Vec<ActionResult>,
}

/// A rejected action, identified by its position in `SettlementDecision::actions`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RejectedAction {
    pub index: usize,
    pub kind: ActionKind,
    pub error: ActionError,
}
