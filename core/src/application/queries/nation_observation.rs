//! What one nation agent may see: its own treasury, stock, policy and a summary
//! of each own settlement. Foreign settlements expose their public locations
//! and owners, as they do to settlement agents choosing trade partners.
use super::observation::ResourceAmounts;
use super::troop_observation::TroopObservation;
use crate::ids::{ArmyId, NationId, SettlementId};
use crate::military::{Recruitment, Unit};
use crate::nation::decree::{DecreeEffects, DecreeId, DecreeState};
use crate::nation::diplomacy::{Proposal, Relation};
use crate::nation::report::NationTurnReport;
use crate::world::Conscription;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct NationObservation {
    /// Completed global turns when the observation was generated.
    pub turn: u64,
    pub nation_id: NationId,
    pub capital: SettlementId,
    /// Remaining turns of the penalty for losing the capital; zero when none.
    pub capital_loss_turns: u32,
    pub tax_rate: f32,
    #[serde(default)]
    pub war_weariness: u8,
    pub treasury: u64,
    /// National stock, ascending resource; zero amounts are omitted.
    pub stock: ResourceAmounts,
    /// Materials stored in total and the capacity they share. The stock may
    /// exceed the capacity after losing a settlement; then it accepts nothing.
    pub stock_total: u64,
    pub stock_capacity: u32,
    /// Own settlements, ascending ID.
    pub settlements: Vec<OwnedSettlementObservation>,
    /// Other nations still in the game, ascending ID.
    pub other_nations: Vec<NationId>,
    /// Public positions and owners of foreign settlements, ascending ID.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub foreign_settlements: Vec<ForeignSettlementObservation>,
    /// Decree slots, states, upkeep and effects (§7).
    pub decrees: DecreesObservation,
    /// Relations, own proposals and the public reputation of all nations (§8).
    pub diplomacy: DiplomacyObservation,
    /// Armies, recruitments, conscription pools and upkeep (§10).
    pub military: MilitaryObservation,
    /// Latest troop observation of each province from own and allied armies
    /// and settlements, ascending province ID (MGS-45). A province missing
    /// here was never observed.
    pub troops: Vec<TroopObservation>,
    /// The nation's report of the latest completed turn; None before the first.
    pub last_turn: Option<NationTurnReport>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ForeignSettlementObservation {
    pub settlement_id: SettlementId,
    pub province_id: usize,
    pub nation_id: NationId,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct OwnedSettlementObservation {
    pub settlement_id: SettlementId,
    pub province_id: usize,
    pub population: u32,
    pub gold: u64,
    /// Turns left of the conquest penalty: the settlement pays half the rate.
    pub conquest_turns: u32,
    /// An enemy army stands in the province: the settlement pays no tax.
    pub under_attack: bool,
    /// Garrison soldiers now (§11.4).
    pub garrison: u32,
    /// Free warehouse space, the limit for material subsidies.
    pub free_capacity: u64,
}

/// What a nation agent needs to choose decrees (§7).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DecreesObservation {
    pub slots: usize,
    /// Slots used by pending and active decrees.
    pub used_slots: usize,
    /// Active turns before a decree can be revoked, and the cooldown after.
    pub minimum_active_turns: u32,
    pub cooldown_turns: u32,
    /// Every decree that is pending, active or cooling down; others are free.
    pub states: BTreeMap<DecreeId, DecreeState>,
    /// Upkeep per active turn of every decree of the catalogue, for the
    /// current number of settlements. Its keys are every decree that exists.
    pub upkeep: BTreeMap<DecreeId, u64>,
    /// Combined effects of the active decrees.
    pub effects: DecreeEffects,
}

/// What a nation agent needs for diplomacy (§8).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DiplomacyObservation {
    /// The relation with every other nation.
    pub relations: BTreeMap<NationId, RelationObservation>,
    /// Nations with which a treaty was broken this turn: no war until the next turn.
    pub warning_period: Vec<NationId>,
    /// Proposals to this nation; `answerable` ones can be answered now.
    pub incoming_proposals: Vec<Proposal>,
    /// This nation's proposals still waiting for an answer.
    pub outgoing_proposals: Vec<Proposal>,
    /// Broken treaties of every nation, this one included (public, §8.4).
    pub reputation: BTreeMap<NationId, u32>,
}

/// The relation with one other nation and how long it has held.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RelationObservation {
    pub relation: Relation,
    /// The global turn in which this relation started; 0 when it has held
    /// since the start of the game. With `turn` it gives e.g. the length of a
    /// war or the age of an alliance.
    pub since_turn: u64,
}

/// What a nation agent needs to command its armies (§10).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MilitaryObservation {
    /// Own armies, ascending ID.
    pub armies: Vec<ArmyObservation>,
    /// Own units not ready yet, in order of recruitment.
    pub recruitments: Vec<Recruitment>,
    /// The conscription pool of every own settlement.
    pub conscription: BTreeMap<SettlementId, Conscription>,
    /// Food and gold the armies need per turn now, from the national stock
    /// and treasury.
    pub food_upkeep: u64,
    pub gold_upkeep: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ArmyObservation {
    pub army_id: ArmyId,
    pub province_id: usize,
    /// Provinces per turn: the speed of the slowest unit.
    pub movement: u32,
    /// The province the army marches to; None when it stays.
    pub destination: Option<usize>,
    pub soldiers: u32,
    /// In army order; positions are used by `split_army`.
    pub units: Vec<Unit>,
}

impl NationObservation {
    pub fn to_json(&self) -> String {
        serde_json::to_string(self).expect("observation values always serialize")
    }
}
