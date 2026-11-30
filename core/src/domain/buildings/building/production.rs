//! Input/labour demand, allocation resolution and exact recipe execution.

use super::{Building, ProductionResult};
use crate::domain::buildings::definition::BuildingBehavior;
use crate::domain::buildings::productivity::{
    ProductionModifier, ProductionModifierContext, ProductionModifierStrategy, ProductionYield,
};
use crate::domain::economy::ResourceType;
use crate::domain::spatial::site::SiteEvaluation;
use std::collections::HashMap;

type Materials<'a> = &'a [(ResourceType, u32)];

impl Building {
    /// The selected catalog recipe or existing programmatic production behaviors.
    fn production_materials(&self) -> impl Iterator<Item = (Materials<'_>, Materials<'_>)> {
        self.selected_recipe()
            .into_iter()
            .map(|recipe| (recipe.inputs.as_slice(), recipe.outputs.as_slice()))
            .chain(
                self.definition
                    .behaviors()
                    .iter()
                    .filter_map(|behavior| match behavior {
                        BuildingBehavior::Production { inputs, outputs } => {
                            Some((inputs.as_slice(), outputs.as_slice()))
                        }
                        BuildingBehavior::StatModifier { .. } => None,
                    }),
            )
    }

    pub fn calculate_demand(&self) -> HashMap<ResourceType, u32> {
        let mut demand = HashMap::new();
        let configured = !self.definition.recipes().is_empty();
        if !self.is_active || (configured && self.selected_recipe().is_none()) {
            return demand;
        }

        let labor_needed = self.requested_workers();
        if labor_needed > 0 {
            demand.insert(ResourceType::Labour, labor_needed);
        }

        for (inputs, _) in self.production_materials() {
            for (resource, amount) in inputs {
                let requested = if configured {
                    (u64::from(*amount) * u64::from(labor_needed))
                        .div_ceil(u64::from(self.definition.max_workers()))
                        as u32
                } else {
                    // Preserve the demand policy of programmatic production behaviors.
                    (f64::from(*amount) * f64::from(self.target_load)).floor() as u32
                };
                if requested > 0 || !configured {
                    *demand.entry(resource.clone()).or_insert(0) += requested;
                }
            }
        }
        demand
    }

    pub(crate) fn produce_from_grants(
        &mut self,
        granted: Option<&HashMap<ResourceType, u32>>,
        site: SiteEvaluation,
        modifier_strategies: &[Box<dyn ProductionModifierStrategy>],
    ) -> ProductionResult {
        let mut material_grants = granted.cloned().unwrap_or_default();

        let labor = material_grants.remove(&ResourceType::Labour).unwrap_or(0);
        if self.is_active
            && (self.definition.recipes().is_empty() || self.selected_recipe().is_some())
        {
            self.current_workers = labor.min(self.definition.max_workers());
        } else {
            self.current_workers = 0;
        }

        self.execute_production(material_grants, site, modifier_strategies)
    }

    fn production_yield(
        &self,
        site: SiteEvaluation,
        modifier_strategies: &[Box<dyn ProductionModifierStrategy>],
    ) -> ProductionYield {
        let context = ProductionModifierContext {
            building: self,
            biome: site.biome,
        };
        let site_modifier = (site.efficiency_percent != 100).then(|| {
            ProductionModifier::multiplicative("site", u32::from(site.efficiency_percent) * 100)
        });
        self.location_productivity.apply_modifiers(
            site_modifier.into_iter().chain(
                modifier_strategies
                    .iter()
                    .filter_map(|strategy| strategy.modifier(&context)),
            ),
        )
    }

    fn execute_production(
        &self,
        mut unused: HashMap<ResourceType, u32>,
        site: SiteEvaluation,
        modifier_strategies: &[Box<dyn ProductionModifierStrategy>],
    ) -> ProductionResult {
        let mut produced = HashMap::new();

        if self.current_workers == 0 {
            return ProductionResult { produced, unused };
        }

        let production_yield = self.production_yield(site, modifier_strategies);

        // Exact fractions avoid floating-point rounding at the withdrawal boundary.
        // Catalog buildings process only their selected recipe; programmatic behaviors
        // preserve definition order against the remaining material balance.
        for (inputs, outputs) in self.production_materials() {
            let mut required: HashMap<&ResourceType, u64> = HashMap::new();
            for (resource, amount) in inputs {
                *required.entry(resource).or_default() += u64::from(*amount);
            }
            let mut numerator = u128::from(self.current_workers);
            let mut denominator = u128::from(self.definition.max_workers());
            for (&resource, &amount) in &required {
                let available = u128::from(unused.get(resource).copied().unwrap_or(0));
                if amount > 0 && available * denominator < u128::from(amount) * numerator {
                    numerator = available;
                    denominator = u128::from(amount);
                }
            }
            if numerator == 0 {
                continue;
            }
            // Aggregate repeated inputs before rounding so each resource is
            // withdrawn once, never exceeding its remaining grant.
            for (resource, amount) in required {
                let consumed = (u128::from(amount) * numerator).div_ceil(denominator);
                if consumed > 0 {
                    let remaining = unused.get_mut(resource).expect("input must be granted");
                    *remaining = remaining
                        .checked_sub(
                            u32::try_from(consumed).expect("consumption cannot exceed grant"),
                        )
                        .expect("recipe cannot consume more than its remaining grant");
                }
            }
            for (resource, amount) in outputs {
                let output = production_yield.scale_output(*amount, numerator, denominator);
                let total = produced.entry(resource.clone()).or_insert(0_u64);
                *total = total.saturating_add(output);
            }
        }
        ProductionResult { produced, unused }
    }
}
