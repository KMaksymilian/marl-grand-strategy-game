//! Adapts nation policy and settlement state to the configured happiness rules.
use super::{World, WorldError};
use crate::ids::{NationId, SettlementId};
use crate::settlement::happiness::{HappinessInputs, HappinessOutcome, HappinessRules};
use crate::settlement::turn_report::TurnReport;

impl World {
    /// Installs rules before play and before any conquest timers have started.
    pub fn set_happiness_rules(&mut self, rules: HappinessRules) -> Result<(), WorldError> {
        if self.happiness_rules.is_some()
            || self.completed_turn() != 0
            || self
                .nations()
                .iter()
                .any(|nation| nation.capital_loss_turns() > 0)
            || self.settlements().any(|settlement| {
                self.nations
                    .ownership(settlement.id())
                    .is_some_and(|ownership| ownership.conquest_turns() > 0)
            })
        {
            return Err(WorldError::HappinessRulesLocked);
        }
        self.happiness_rules = Some(rules);
        Ok(())
    }

    /// Supplies the national weariness value used by all of the nation's settlements.
    pub fn set_war_weariness(
        &mut self,
        nation_id: NationId,
        weariness: u8,
    ) -> Result<(), WorldError> {
        if weariness > 100 {
            return Err(WorldError::InvalidWarWeariness(weariness));
        }
        self.nation_mut(nation_id)?.set_war_weariness(weariness);
        Ok(())
    }

    pub fn settlement_happiness(
        &self,
        id: SettlementId,
    ) -> Result<Option<HappinessOutcome>, WorldError> {
        let settlement = self
            .settlement(id)
            .ok_or(WorldError::MissingSettlement(id))?;
        Ok(self.happiness_rules.as_ref().map(|rules| {
            let ownership = self
                .nations
                .ownership(id)
                .expect("registered settlement has an owner");
            let nation = self
                .nation(ownership.nation())
                .expect("owner is registered");
            let decrees = self.decree_effects(id);
            rules.evaluate(HappinessInputs {
                needs_satisfaction: settlement.last_needs_satisfaction().unwrap_or(0.5),
                tax_rate: nation.tax_rate(),
                monument_happiness: settlement.monument_happiness_bonus(),
                monument_multiplier: decrees.monument_happiness_multiplier,
                decree_happiness: decrees.happiness,
                war_weariness: nation.war_weariness(),
                conquest_turns: ownership.conquest_turns(),
                capital_loss_turns: nation.capital_loss_turns(),
            })
        }))
    }

    pub(super) fn finish_settlement_happiness(
        &mut self,
        id: SettlementId,
        happiness: Option<HappinessOutcome>,
        effective_tax_rate: f32,
        report: &mut TurnReport,
    ) {
        if let (Some(rules), Some(happiness)) = (&self.happiness_rules, happiness) {
            self.settlements
                .get_mut(id)
                .expect("registered settlement")
                .finish_happiness_turn(rules, happiness, effective_tax_rate, report);
        }
    }
}
