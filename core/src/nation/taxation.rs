//! Taxation (gameplay specification §6): the rate rule and the reports written
//! when the owning nation takes its share of each settlement's material
//! production and recurring gold income.
use crate::economy::ResourceType;
use crate::economy::rate::{RATE_SCALE, rate_millionths};
use crate::ids::{NationId, SettlementId};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub type MaterialTotals = BTreeMap<ResourceType, u64>;

/// The tax on `amount` whole units at `rate`, rounded down: a settlement never
/// pays a fraction of a unit and never more than it has; 100% takes everything.
///
/// The `f32` rate is first rounded to six decimals: an `f32` keeps about seven
/// significant digits, so 0.29 is stored as 0.28999999… and would tax 100
/// units as 28. Rounding restores the 0.29 the agent meant.
pub fn tax_amount(rate: f32, amount: u64) -> u64 {
    let millionths = rate_millionths(rate).min(RATE_SCALE);
    let tax = u128::from(amount) * millionths / RATE_SCALE;
    u64::try_from(tax).expect("tax is bounded by the input amount")
}

/// Which share of the nation's rate a settlement pays this turn (§6).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TaxStatus {
    /// The full rate.
    Regular,
    /// Half the rate while the conquest penalty lasts.
    FreshlyConquered,
    /// No tax: an enemy army stands in the province.
    UnderAttack,
}

impl TaxStatus {
    /// The rate actually paid for the nation's `rate`.
    pub fn effective_rate(self, rate: f32) -> f32 {
        match self {
            Self::Regular => rate,
            Self::FreshlyConquered => rate / 2.0,
            Self::UnderAttack => 0.0,
        }
    }
}

/// Taxes of one settlement in one turn.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SettlementTaxReport {
    pub nation_id: NationId,
    pub status: TaxStatus,
    /// The nation's rate.
    pub nominal_rate: f32,
    /// The rate actually applied: nominal, half or zero (see `status`).
    pub effective_rate: f32,
    /// Rate on unit equipment (bronze, planks, tools, cattle, steel) under
    /// the Military Levy: `min(1, effective_rate × military_levy_multiplier)`.
    /// None without the decree.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub levy_rate: Option<f32>,
    /// Materials taken from this turn's gross production, per resource and
    /// rounded down. Every produced material is taxed, intermediate goods too
    /// (grain, and bread made from earlier grain, both count).
    pub production_tax: MaterialTotals,
    /// Whole gold taken from this turn's recurring income.
    #[serde(default)]
    pub gold_tax: u64,
}

/// What a nation collected in one turn.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NationTaxReport {
    /// Production taxes of all own settlements stored in the national stock.
    pub stock_received: MaterialTotals,
    /// Production taxes that did not fit the stock's capacity; they are lost.
    pub stock_lost: MaterialTotals,
    /// Gold taxes credited to the national treasury.
    #[serde(default)]
    pub gold_received: u64,
    /// Gold taxes that did not fit the national treasury's balance.
    #[serde(default)]
    pub gold_lost: u128,
    /// Every own settlement's taxes, ascending ID.
    pub settlements: BTreeMap<SettlementId, SettlementTaxReport>,
    /// Customs duties of trades with foreign caravans and markets stored in
    /// the national stock (§8.3).
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub tariffs_received: MaterialTotals,
    /// Customs duties that did not fit the stock's capacity; they are lost.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub tariffs_lost: MaterialTotals,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn taxes_round_down_to_whole_units_without_float_artifacts() {
        assert_eq!(tax_amount(0.1, 100), 10);
        assert_eq!(tax_amount(0.1, 99), 9, "9.9 rounds down");
        assert_eq!(tax_amount(0.1, 9), 0, "less than one unit is not taxed");
        assert_eq!(tax_amount(0.29, 100), 29, "not 28 from 0.28999999 in f32");
        assert_eq!(tax_amount(0.07, 100), 7);
        assert_eq!(tax_amount(0.57, 100), 57);
        assert_eq!(tax_amount(0.333_333, 3), 0);
        assert_eq!(tax_amount(0.0, u64::from(u32::MAX)), 0);
        assert_eq!(tax_amount(1.0, 12_345), 12_345);
        assert_eq!(tax_amount(1.0, u64::from(u32::MAX)), u64::from(u32::MAX));
    }

    #[test]
    fn status_sets_the_effective_rate() {
        assert_eq!(TaxStatus::Regular.effective_rate(0.2), 0.2);
        assert_eq!(TaxStatus::FreshlyConquered.effective_rate(0.2), 0.1);
        assert_eq!(TaxStatus::UnderAttack.effective_rate(0.2), 0.0);
    }

    #[test]
    fn full_width_balances_are_taxed_without_rounding_up() {
        assert_eq!(tax_amount(0.1, u64::MAX), u64::MAX / 10);
        assert_eq!(tax_amount(0.5, u64::MAX), u64::MAX / 2);
        assert_eq!(tax_amount(1.0, u64::MAX), u64::MAX);
    }
}
