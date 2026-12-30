//! Input/labour demand, allocation resolution and exact recipe execution.

use super::{Building, ProductionResult};
use crate::buildings::definition::ProductionRecipe;
use crate::buildings::productivity::{
    OutputFactors, ProductionModifier, ProductionModifierContext, ProductionModifierStrategy,
    ProductionYield,
};
use crate::economy::ResourceType;
use crate::spatial::site::SiteEvaluation;
use std::collections::HashMap;

impl Building {
    pub fn calculate_demand(&self) -> HashMap<ResourceType, u32> {
        let mut demand = HashMap::new();
        if !self.is_active
            || (!self.definition.recipes().is_empty() && self.selected_recipe().is_none())
        {
            return demand;
        }

        let labor_needed = self.requested_workers();
        if labor_needed > 0 {
            demand.insert(ResourceType::Labour, labor_needed);
            if let Some(recipe) = self.selected_recipe() {
                recipe.add_input_demand(&mut demand, labor_needed, self.definition.max_workers());
            }
        }
        demand
    }

    pub(crate) fn produce_from_grants(
        &mut self,
        granted: Option<&HashMap<ResourceType, u32>>,
        site: SiteEvaluation,
        modifier_strategies: &[std::sync::Arc<dyn ProductionModifierStrategy>],
        output_factors: &OutputFactors,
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

        match self.selected_recipe().filter(|_| self.current_workers > 0) {
            Some(recipe) => recipe.execute(
                material_grants,
                self.current_workers,
                self.definition.max_workers(),
                self.production_yield(site, modifier_strategies),
                output_factors,
            ),
            None => ProductionResult {
                produced: HashMap::new(),
                unused: material_grants,
            },
        }
    }

    fn production_yield(
        &self,
        site: SiteEvaluation,
        modifier_strategies: &[std::sync::Arc<dyn ProductionModifierStrategy>],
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
}

impl ProductionRecipe {
    fn add_input_demand(
        &self,
        demand: &mut HashMap<ResourceType, u32>,
        workers: u32,
        capacity: u32,
    ) {
        for (resource, amount) in &self.inputs {
            let requested =
                (u64::from(*amount) * u64::from(workers)).div_ceil(u64::from(capacity)) as u32;
            demand.insert(resource.clone(), requested);
        }
    }

    fn execute(
        &self,
        mut unused: HashMap<ResourceType, u32>,
        workers: u32,
        capacity: u32,
        production_yield: ProductionYield,
        output_factors: &OutputFactors,
    ) -> ProductionResult {
        let mut produced = HashMap::new();
        // Exact fractions avoid floating-point rounding at the withdrawal boundary.
        let mut numerator = u128::from(workers);
        let mut denominator = u128::from(capacity);
        for (resource, amount) in &self.inputs {
            let amount = u128::from(*amount);
            let available = u128::from(unused.get(resource).copied().unwrap_or(0));
            if available * denominator < amount * numerator {
                numerator = available;
                denominator = amount;
            }
        }
        if numerator == 0 {
            return ProductionResult { produced, unused };
        }

        // Materials are canonical and unique within the validated recipe.
        for (resource, amount) in &self.inputs {
            let consumed = (u128::from(*amount) * numerator).div_ceil(denominator);
            let remaining = unused.get_mut(resource).expect("input must be granted");
            *remaining = remaining
                .checked_sub(u32::try_from(consumed).expect("consumption cannot exceed grant"))
                .expect("recipe cannot consume more than its remaining grant");
        }

        for (resource, amount) in &self.outputs {
            let output = production_yield
                .scaled(output_factors.get(resource))
                .scale_output(*amount, numerator, denominator);
            produced.insert(resource.clone(), output);
        }
        ProductionResult { produced, unused }
    }
}
