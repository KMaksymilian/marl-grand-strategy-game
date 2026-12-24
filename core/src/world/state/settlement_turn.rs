use super::{World, WorldError};
use crate::buildings::productivity::{OutputFactors, ProductionFactor};
use crate::economy::rate::{change_factor_millionths, exact_fraction};
use crate::ids::SettlementId;
use crate::settlement::FoodRation;
use crate::settlement::turn_report::TurnReport;
use crate::settlement::{AllocatedTurn, ConsumedTurn, PreparedTurn, ProducedTurn};
use crate::world::pathfinding::path_finder::PathFinder;
use crate::world::settlement_environment::MapSettlementEnvironment;

impl World {
    pub(crate) fn allocate_settlement_turn(
        &mut self,
        id: SettlementId,
        prepared: PreparedTurn,
    ) -> AllocatedTurn {
        let ration = self.food_ration(id);
        let settlement = self.settlement_mut(id).expect("registered settlement");
        settlement.set_food_ration(ration);
        settlement.allocate_turn(prepared)
    }

    /// The food ration of the settlement under its owner's decrees (Food
    /// Rationing, §7): food materials × `max(0, 1 + food_consumption)`;
    /// None without a change.
    pub fn food_ration(&self, id: SettlementId) -> Option<FoodRation> {
        let change = self.decree_effects(id).food_consumption;
        if change == 0.0 {
            return None;
        }
        let factor = change_factor_millionths(change);
        let materials = self
            .resource_catalog
            .materials()
            .iter()
            .filter(|resource| {
                self.resource_catalog
                    .get(*resource)
                    .is_some_and(|definition| definition.food_class().is_some())
            })
            .cloned()
            .collect();
        Some(FoodRation {
            materials: std::sync::Arc::new(materials),
            factor_millionths: factor,
        })
    }

    pub(crate) fn consume_settlement_turn(
        &mut self,
        id: SettlementId,
        allocated: AllocatedTurn,
    ) -> ConsumedTurn {
        self.settlement_mut(id)
            .expect("registered settlement")
            .consume_turn(allocated)
    }

    pub(crate) fn progress_settlement_construction(
        &mut self,
        id: SettlementId,
        consumed: &ConsumedTurn,
    ) {
        self.settlement_mut(id)
            .expect("registered settlement")
            .progress_construction(consumed);
    }

    pub(crate) fn produce_settlement_turn(
        &mut self,
        id: SettlementId,
        consumed: ConsumedTurn,
    ) -> ProducedTurn {
        let factors = self.output_factors(id);
        self.settlement_mut(id)
            .expect("registered settlement")
            .produce_turn(consumed, &factors)
    }

    /// Multipliers of the settlement's output by material: `1 + Σ decree
    /// production changes` that apply to the material (at least 0), times
    /// `siege_production_multiplier` while it is under attack (§9, §11.2).
    pub(crate) fn output_factors(&self, id: SettlementId) -> OutputFactors {
        let effects = self.decree_effects(id);
        let siege = self
            .is_under_attack(id)
            .then(|| self.unit_catalog.rules().siege_production_multiplier)
            .filter(|&multiplier| multiplier != 1.0)
            .map(exact_fraction);
        let one = ProductionFactor::from_integer(1.into());
        let zero = ProductionFactor::from_integer(0.into());
        let mut factors = OutputFactors::new();
        for resource in self.resource_catalog.materials() {
            let change = self
                .resource_catalog
                .get(resource)
                .map_or(0.0, |definition| effects.production_change(definition));
            let mut factor = if change == 0.0 {
                None
            } else {
                Some((&one + exact_fraction(change)).max(zero.clone()))
            };
            if let Some(siege) = &siege {
                factor = Some(factor.unwrap_or_else(|| one.clone()) * siege);
            }
            if let Some(factor) = factor {
                factors.insert(resource.clone(), factor);
            }
        }
        factors
    }

    pub(crate) fn finish_settlement_turn(
        &mut self,
        id: SettlementId,
        produced: ProducedTurn,
        effective_tax_rate: f32,
        finder: &mut PathFinder,
    ) -> Result<TurnReport, WorldError> {
        let happiness = self.settlement_happiness(id)?;
        let settlement = self
            .settlements
            .get_mut(id)
            .ok_or(WorldError::MissingSettlement(id))?;
        let mut environment = MapSettlementEnvironment::new(&self.map, finder, &mut self.territory);
        let mut report = settlement.finish_turn(produced, &mut environment);
        self.finish_settlement_happiness(id, happiness, effective_tax_rate, &mut report);
        Ok(report)
    }
}
