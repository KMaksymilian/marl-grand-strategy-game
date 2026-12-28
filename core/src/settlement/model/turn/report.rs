use crate::economy::allocation::{AllocationRecipient, AllocationResult};
use crate::economy::{ResourceInventory, ResourceType};
use crate::ids::SettlementId;
pub use crate::settlement::model::economy::ConsumptionResult;
use crate::settlement::projects::ProjectOutcome;
use crate::trade::caravan::CaravanOutcome;
use crate::trade::execution::TradeExecution;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet, HashMap};

pub type MaterialTotals = BTreeMap<ResourceType, u64>;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum InventoryLossStage {
    Returns,
    ProductionBuffer,
    Warehouse,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct InventoryLoss {
    pub resource: ResourceType,
    pub amount: u64,
    pub stage: InventoryLossStage,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct InventoryTurnReport {
    /// Main inventory, pending production and goods in orders accepted for this turn.
    pub opening_stock: MaterialTotals,
    pub closing_stock: MaterialTotals,
    pub produced: MaterialTotals,
    pub returned: MaterialTotals,
    pub population_consumed: MaterialTotals,
    pub project_consumed: MaterialTotals,
    pub production_consumed: MaterialTotals,
    /// Materials reserved by the market or carried by the turn's funded orders.
    pub trade_reserved: MaterialTotals,
    /// Materials coming back from trade (purchases, unsold stock, caravans), before losses.
    pub trade_received: MaterialTotals,
    /// Production tax taken by the owning nation from `produced` before it is
    /// stored (gameplay §6).
    pub taxed: MaterialTotals,
    pub losses: Vec<InventoryLoss>,
}

impl InventoryTurnReport {
    pub(crate) fn snapshot(
        main: &ResourceInventory,
        pending: &ResourceInventory,
    ) -> MaterialTotals {
        let mut stock = MaterialTotals::new();
        for (resource, &amount) in main.resources().iter().chain(pending.resources()) {
            if *resource != ResourceType::Labour && amount > 0 {
                *stock.entry(resource.clone()).or_default() += u64::from(amount);
            }
        }
        stock
    }

    pub(crate) fn from_allocations(
        opening_stock: MaterialTotals,
        allocations: &AllocationResult,
    ) -> Self {
        let mut report = Self {
            opening_stock,
            ..Self::default()
        };
        for (recipient, grants) in allocations {
            let consumed = match recipient {
                AllocationRecipient::Population => &mut report.population_consumed,
                AllocationRecipient::Project(_) => &mut report.project_consumed,
                AllocationRecipient::Building(_) => &mut report.production_consumed,
            };
            for (resource, &amount) in grants {
                if *resource != ResourceType::Labour && amount > 0 {
                    *consumed.entry(resource.clone()).or_default() += u64::from(amount);
                }
            }
        }
        report
    }

    pub(crate) fn record_production(
        &mut self,
        produced: &HashMap<ResourceType, u64>,
        returned: &HashMap<ResourceType, u64>,
    ) {
        self.produced = produced
            .iter()
            .filter(|(res, amount)| **res != ResourceType::Labour && **amount > 0)
            .map(|(res, &amount)| (res.clone(), amount))
            .collect();
        self.returned = returned
            .iter()
            .filter(|(res, amount)| **res != ResourceType::Labour && **amount > 0)
            .map(|(res, &amount)| (res.clone(), amount))
            .collect();
        for (resource, &amount) in &self.returned {
            let granted = self
                .production_consumed
                .entry(resource.clone())
                .or_default();
            *granted = granted
                .checked_sub(amount)
                .expect("returned materials cannot exceed building grants");
        }
    }

    /// Checks each material separately; internal returns are not new production.
    pub fn is_balanced(&self) -> bool {
        let resources: BTreeSet<_> = [
            &self.opening_stock,
            &self.closing_stock,
            &self.produced,
            &self.population_consumed,
            &self.project_consumed,
            &self.production_consumed,
            &self.trade_reserved,
            &self.trade_received,
            &self.taxed,
        ]
        .into_iter()
        .flat_map(|totals| totals.keys())
        .chain(self.losses.iter().map(|loss| &loss.resource))
        .filter(|resource| **resource != ResourceType::Labour)
        .collect();
        resources.into_iter().all(|resource| {
            let amount =
                |totals: &MaterialTotals| u128::from(totals.get(resource).copied().unwrap_or(0));
            let losses: u128 = self
                .losses
                .iter()
                .filter(|loss| &loss.resource == resource)
                .map(|loss| u128::from(loss.amount))
                .sum();
            amount(&self.opening_stock) + amount(&self.produced) + amount(&self.trade_received)
                == amount(&self.closing_stock)
                    + amount(&self.population_consumed)
                    + amount(&self.project_consumed)
                    + amount(&self.production_consumed)
                    + amount(&self.trade_reserved)
                    + amount(&self.taxed)
                    + losses
        })
    }
}

/// Results of one settlement turn. Pending projects produce no outcome entry.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct TurnReport {
    pub consumption: ConsumptionResult,
    pub projects: Vec<ProjectOutcome>,
    pub inventory: InventoryTurnReport,
    pub trade: TradeTurnReport,
    pub gold: GoldTurnReport,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub happiness: Option<HappinessTurnReport>,
    /// Taxes paid to the owning nation; set by the global turn (`None` only
    /// when a settlement runs its phases alone, e.g. in unit tests).
    pub taxation: Option<crate::nation::taxation::SettlementTaxReport>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct GoldTurnReport {
    /// Liquid gold and funded orders awaiting departure, after commands.
    pub opening_balance: u128,
    /// Liquid gold after trade returns and regular income.
    pub closing_balance: u64,
}

impl TurnReport {
    /// Reconciles the post-command opening gold with disbursements and actual credits.
    pub fn is_gold_balanced(&self) -> bool {
        let income = self
            .happiness
            .as_ref()
            .map_or(0, |report| report.gold_credited);
        let inflow = u128::from(self.trade.gold_received) + u128::from(income);
        self.gold
            .opening_balance
            .checked_add(inflow)
            .is_some_and(|available| {
                available.checked_sub(self.trade.gold_reserved())
                    == Some(u128::from(self.gold.closing_balance))
            })
    }
}

#[derive(Debug, Clone, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct HappinessTurnReport {
    pub score: f64,
    pub demographics: crate::settlement::happiness::DemographicOutcome,
    /// Recurring gold income before tax.
    pub gold_income: u64,
    /// Whole gold levied on recurring income.
    #[serde(default)]
    pub gold_tax: u64,
    /// After-tax income that fit the settlement's balance.
    pub gold_credited: u64,
}

/// A trade made at this settlement's market with a visiting caravan.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct MarketTrade {
    pub caravan_sender_id: SettlementId,
    /// Seen from this settlement.
    pub execution: TradeExecution,
    /// Units of the trade withheld from the buyer as customs duties
    /// (§8.3); the buyer received `units − duty`.
    #[serde(skip_serializing_if = "is_zero_units")]
    pub duty: u32,
}

fn is_zero_units(units: &u32) -> bool {
    *units == 0
}

/// Funded cargo presented for routing at the end of the turn.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DispatchedCaravan {
    pub receiver_id: SettlementId,
    pub cargo: MaterialTotals,
    pub gold: u64,
    /// Isolated settlement turns do not assign routes.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub route: Option<CaravanDepartureRoute>,
}

impl DispatchedCaravan {
    pub(crate) fn from_cargo(cargo: &crate::trade::caravan::CaravanCargo) -> Self {
        Self {
            receiver_id: cargo.receiver_id,
            cargo: cargo
                .book
                .goods_for_sale()
                .into_iter()
                .map(|(resource, units)| (resource, u64::from(units)))
                .collect(),
            gold: u64::try_from(cargo.book.gold()).expect("departure gold comes from one treasury"),
            route: None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CaravanDepartureRoute {
    Routed,
    NoRoute,
    ReceiverMissing,
    /// The nations are at war or under an embargo (§8.1); the caravan stayed.
    TradeBlocked,
}

/// A caravan unloaded this turn.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ReturnedCaravan {
    pub receiver_id: SettlementId,
    pub outcome: CaravanOutcome,
    /// Seen from this settlement.
    pub trades: Vec<TradeExecution>,
    /// Goods brought home (purchases and unsold stock), before warehouse losses.
    pub cargo: MaterialTotals,
    /// Gold credited to the settlement from this return.
    pub gold: u64,
    /// Gold from this return that exceeded the remaining treasury capacity.
    #[serde(skip_serializing_if = "is_zero_gold")]
    pub gold_overflow: u128,
}

fn is_zero_gold(amount: &u128) -> bool {
    *amount == 0
}

/// Trade activity of one settlement turn.
///
/// Material flows are also part of `InventoryTurnReport` (`trade_reserved` and
/// `trade_received`), so `is_balanced()` covers trade. Returned goods are stored
/// together with production, so their losses appear there with the same stages.
/// Gold is reported only here.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct TradeTurnReport {
    /// Stock and gold reserved by the local market book.
    pub market_reserved: MaterialTotals,
    pub market_gold_reserved: u64,
    pub market_trades: Vec<MarketTrade>,
    /// Purchases and unsold stock collected from the market book.
    pub market_bought: MaterialTotals,
    pub market_unsold: MaterialTotals,
    pub caravans_dispatched: Vec<DispatchedCaravan>,
    /// Retained for report compatibility. Unfundable orders are rejected at acceptance.
    pub unfunded_caravan_orders: Vec<SettlementId>,
    pub caravans_returned: Vec<ReturnedCaravan>,
    /// All materials returned from trade this turn, before warehouse losses.
    pub received: MaterialTotals,
    /// Gold credited from the market book and returning caravans.
    pub gold_received: u64,
    /// Gold from trade that exceeded the remaining treasury capacity.
    #[serde(skip_serializing_if = "is_zero_gold")]
    pub gold_overflow: u128,
    /// Customs duties taken at this market, per receiving nation; they go
    /// to the national stocks (§8.3).
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub duties: BTreeMap<crate::ids::NationId, MaterialTotals>,
}

impl TradeTurnReport {
    /// Executions at the local market plus those of caravans unloaded this turn.
    pub fn trade_count(&self) -> usize {
        self.market_trades.len()
            + self
                .caravans_returned
                .iter()
                .map(|caravan| caravan.trades.len())
                .sum::<usize>()
    }

    /// Materials taken from stock this turn by the market and new caravans.
    pub fn reserved(&self) -> MaterialTotals {
        let mut reserved = self.market_reserved.clone();
        for caravan in &self.caravans_dispatched {
            for (resource, &amount) in &caravan.cargo {
                *reserved.entry(resource.clone()).or_default() += amount;
            }
        }
        reserved
    }

    /// Gold taken from the treasury this turn by the market and new caravans.
    pub fn gold_reserved(&self) -> u128 {
        u128::from(self.market_gold_reserved)
            + self
                .caravans_dispatched
                .iter()
                .map(|caravan| u128::from(caravan.gold))
                .sum::<u128>()
    }
}
