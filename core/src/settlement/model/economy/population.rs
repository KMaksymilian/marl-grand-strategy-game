mod config;

use crate::economy::ResourceType;
use crate::economy::allocation::{AllocationRecipient, DemandRequest};
use serde::Serialize;
use std::cmp::Reverse;
use std::collections::{BTreeSet, HashMap};
use std::sync::Arc;

pub use config::NeedsConfigError;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ConsumptionResult {
    pub satisfaction_percent: f32,
    pub missing_resources: Vec<ResourceType>,
}

#[derive(Debug, Clone)]
pub struct NeedTier {
    pub min_population: u32,
    pub needs_per_capita: HashMap<ResourceType, u32>,
}

#[derive(Debug, Default)]
pub struct NeedRegistry {
    tiers: Vec<NeedTier>,
}

impl NeedRegistry {
    pub fn new(mut tiers: Vec<NeedTier>) -> Self {
        tiers.sort_by_key(|tier| Reverse(tier.min_population));
        Self { tiers }
    }

    pub fn get_active_tiers(&self, population: u32) -> impl Iterator<Item = &NeedTier> {
        self.tiers
            .iter()
            .filter(move |tier| population >= tier.min_population)
    }

    pub(in crate::settlement) fn materials(&self) -> impl Iterator<Item = &ResourceType> {
        self.tiers
            .iter()
            .flat_map(|tier| &tier.needs_per_capita)
            .filter(|(_, amount)| **amount > 0)
            .map(|(resource, _)| resource)
    }
}

/// Food Rationing (§7): the population needs `factor_millionths / 1e6` of
/// its food materials (raw and processed food), rounded down.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FoodRation {
    pub materials: Arc<BTreeSet<ResourceType>>,
    pub factor_millionths: u128,
}

impl FoodRation {
    fn apply(&self, resource: &ResourceType, required: u64) -> u64 {
        if !self.materials.contains(resource) {
            return required;
        }
        let rationed =
            u128::from(required) * self.factor_millionths / crate::economy::rate::RATE_SCALE;
        u64::try_from(rationed).unwrap_or(u64::MAX)
    }
}

#[derive(Debug, Clone)]
pub struct PopulationManager {
    pub population: u32,
    pub registry: Arc<NeedRegistry>,
    /// The ration of this turn; set by the world before allocation.
    ration: Option<FoodRation>,
}

impl PopulationManager {
    pub fn new(population: u32, registry: Arc<NeedRegistry>) -> Self {
        Self {
            population,
            registry,
            ration: None,
        }
    }

    pub(in crate::settlement) fn set_ration(&mut self, ration: Option<FoodRation>) {
        self.ration = ration;
    }

    pub fn generate_requests(&self) -> Vec<DemandRequest> {
        let demand = self.calculate_demand();
        if demand.is_empty() {
            return Vec::new();
        }
        vec![DemandRequest {
            recipient: AllocationRecipient::Population,
            demand,
        }]
    }

    /// Use the same whole resource units as inventories, recipes and projects.
    /// Request generation and satisfaction evaluation share this demand.
    pub(crate) fn calculate_demand(&self) -> HashMap<ResourceType, u32> {
        self.calculate_demand_under(self.ration.as_ref())
    }

    /// The demand under a given ration instead of this turn's.
    pub(crate) fn calculate_demand_under(
        &self,
        ration: Option<&FoodRation>,
    ) -> HashMap<ResourceType, u32> {
        self.material_demand_under(ration)
            .into_iter()
            .map(|(resource, amount)| (resource, inventory_quantity(amount)))
            .collect()
    }

    fn material_demand(&self) -> HashMap<ResourceType, u64> {
        self.material_demand_under(self.ration.as_ref())
    }

    fn material_demand_under(&self, ration: Option<&FoodRation>) -> HashMap<ResourceType, u64> {
        if self.population == 0 {
            return HashMap::new();
        }
        let mut per_capita = HashMap::new();
        for tier in self.registry.get_active_tiers(self.population) {
            for (resource, &amount) in &tier.needs_per_capita {
                let total = per_capita.entry(resource.clone()).or_insert(0_u32);
                *total = total
                    .checked_add(amount)
                    .expect("per-capita demand exceeds u32 capacity");
            }
        }
        per_capita
            .into_iter()
            .filter_map(|(resource, amount)| {
                let required = u64::from(amount) * u64::from(self.population);
                let required = ration.map_or(required, |ration| ration.apply(&resource, required));
                (required > 0).then_some((resource, required))
            })
            .collect()
    }

    pub(in crate::settlement) fn process_allocation(
        &self,
        grants: Option<&HashMap<ResourceType, u32>>,
    ) -> ConsumptionResult {
        let mut material_required = 0_u128;
        let mut material_satisfied = 0_u128;
        let mut missing_resources = Vec::new();
        let received = |resource: &ResourceType| {
            u64::from(
                grants
                    .and_then(|grants| grants.get(resource))
                    .copied()
                    .unwrap_or(0),
            )
        };

        for (resource, required) in self.material_demand() {
            material_required += u128::from(required);
            let satisfied = received(&resource).min(required);
            material_satisfied += u128::from(satisfied);
            if satisfied < required {
                missing_resources.push(resource);
            }
        }

        missing_resources.sort_unstable();
        let satisfaction_percent = if material_required > 0 {
            (material_satisfied as f64 / material_required as f64) as f32
        } else {
            1.0
        };

        ConsumptionResult {
            satisfaction_percent,
            missing_resources,
        }
    }
}

fn inventory_quantity(amount: u64) -> u32 {
    u32::try_from(amount).unwrap_or(u32::MAX)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::economy::ResourceType;
    use crate::test_support::material;
    use std::collections::HashMap;
    use std::sync::Arc;

    fn manager_with_tiers(population: u32, needs: &[&[(ResourceType, u32)]]) -> PopulationManager {
        let tiers = needs
            .iter()
            .map(|needs| NeedTier {
                min_population: 0,
                needs_per_capita: needs.iter().cloned().collect(),
            })
            .collect();
        PopulationManager::new(population, Arc::new(NeedRegistry::new(tiers)))
    }

    #[test]
    fn integer_needs_use_the_same_demand_for_requests_and_evaluation() {
        let manager = manager_with_tiers(4, &[&[(material("grain"), 3)]]);
        let requests = manager.generate_requests();
        assert_eq!(requests[0].demand[&material("grain")], 12);
        let result = manager.process_allocation(Some(&requests[0].demand));
        assert_eq!(result.satisfaction_percent, 1.0);
        assert!(result.missing_resources.is_empty());
    }

    #[test]
    fn repeated_resources_across_tiers_are_summed_in_the_same_units() {
        let manager =
            manager_with_tiers(3, &[&[(material("grain"), 1)], &[(material("grain"), 2)]]);
        let requests = manager.generate_requests();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].demand[&material("grain")], 9);
    }

    #[test]
    fn excess_of_one_good_cannot_compensate_for_another_missing_good() {
        let manager = manager_with_tiers(1, &[&[(material("grain"), 1), (material("wood"), 1)]]);
        let result = manager.process_allocation(Some(&HashMap::from([
            (material("grain"), 2),
            (material("stone"), 100),
        ])));
        assert_eq!(result.satisfaction_percent, 0.5);
        assert_eq!(result.missing_resources, vec![material("wood")]);
    }

    #[test]
    fn one_unit_need_is_missing_without_its_grant() {
        let manager = manager_with_tiers(1, &[&[(material("grain"), 1)]]);
        let result = manager.process_allocation(None);
        assert_eq!(result.satisfaction_percent, 0.0);
        assert_eq!(result.missing_resources, vec![material("grain")]);
    }

    #[test]
    fn zero_needs_generate_no_requests() {
        let manager = manager_with_tiers(10, &[&[(material("grain"), 0)]]);
        assert!(manager.generate_requests().is_empty());
        assert_eq!(manager.process_allocation(None).satisfaction_percent, 1.0);
    }

    #[test]
    fn zero_population_has_no_needs_even_when_tier_zero_is_active() {
        let manager = manager_with_tiers(0, &[&[(material("grain"), 1)]]);
        assert!(manager.generate_requests().is_empty());
        let result = manager.process_allocation(Some(&HashMap::from([(material("grain"), 100)])));
        assert_eq!(result.satisfaction_percent, 1.0);
        assert!(result.missing_resources.is_empty());
    }

    #[test]
    fn complete_and_excess_grants_always_produce_full_satisfaction() {
        for population in 1..=5 {
            for rate in 0..=5 {
                let manager = manager_with_tiers(
                    population,
                    &[&[(material("grain"), rate), (material("wood"), 1)]],
                );
                let requests = manager.generate_requests();
                let demand = &requests[0].demand;
                let complete = manager.process_allocation(Some(demand));
                assert_eq!(complete.satisfaction_percent, 1.0);
                assert!(complete.missing_resources.is_empty());
                let excess: HashMap<_, _> = demand
                    .iter()
                    .map(|(resource, &amount)| (resource.clone(), amount + 1))
                    .collect();
                assert_eq!(
                    manager
                        .process_allocation(Some(&excess))
                        .satisfaction_percent,
                    1.0
                );
            }
        }
    }

    #[test]
    fn integer_demands_keep_large_quantities_exact() {
        for population in [16_777_219, u32::MAX] {
            let manager = manager_with_tiers(
                population,
                &[&[(material("grain"), 1), (material("wood"), 1)]],
            );
            let requests = manager.generate_requests();
            assert_eq!(requests[0].demand[&material("grain")], population);
            assert_eq!(requests[0].demand[&material("wood")], population);
            let result = manager.process_allocation(Some(&requests[0].demand));
            assert_eq!(result.satisfaction_percent, 1.0);
            assert!(result.missing_resources.is_empty());
        }
    }

    #[test]
    #[should_panic(expected = "per-capita demand exceeds u32 capacity")]
    fn overflowing_per_capita_sum_is_rejected() {
        manager_with_tiers(
            1,
            &[&[(material("grain"), u32::MAX)], &[(material("grain"), 1)]],
        )
        .generate_requests();
    }

    #[test]
    fn large_population_demand_caps_the_request_but_reports_the_shortage() {
        let resource = material("grain");
        let manager = manager_with_tiers(2, &[&[(resource.clone(), u32::MAX)]]);
        assert_eq!(manager.generate_requests()[0].demand[&resource], u32::MAX);
        let grants = HashMap::from([(resource.clone(), u32::MAX)]);
        let result = manager.process_allocation(Some(&grants));
        assert_eq!(result.satisfaction_percent, 0.5);
        assert_eq!(result.missing_resources, vec![resource]);
    }

    fn create_test_registry() -> Arc<NeedRegistry> {
        let mut t1_needs = HashMap::new();
        t1_needs.insert(material("grain"), 1);

        let mut t2_needs = HashMap::new();
        t2_needs.insert(material("wood"), 1);

        let tiers = vec![
            NeedTier {
                min_population: 1,
                needs_per_capita: t1_needs,
            },
            NeedTier {
                min_population: 50,
                needs_per_capita: t2_needs,
            },
        ];

        Arc::new(NeedRegistry::new(tiers))
    }

    #[test]
    fn test_registry_active_tiers_accumulation() {
        let registry = create_test_registry();

        let active_for_20: Vec<_> = registry.get_active_tiers(20).collect();
        assert_eq!(active_for_20.len(), 1);
        assert_eq!(active_for_20[0].min_population, 1);

        let active_for_60: Vec<_> = registry.get_active_tiers(60).collect();
        assert_eq!(active_for_60.len(), 2, "Both tiers should be active.");
    }

    #[test]
    fn test_generate_requests_cumulative() {
        let registry = create_test_registry();
        let manager = PopulationManager::new(100, registry);

        let requests = manager.generate_requests();

        assert_eq!(
            requests.len(),
            1,
            "All active tiers should generate one combined population request."
        );

        // Verify the Grain request
        let grain_req = requests
            .iter()
            .find(|r| r.demand.contains_key(&material("grain")))
            .unwrap();
        assert_eq!(
            *grain_req.demand.get(&material("grain")).unwrap(),
            100,
            "Grain should be requested for first tier."
        );

        // Verify the Wood request
        let wood_req = requests
            .iter()
            .find(|r| r.demand.contains_key(&material("wood")))
            .unwrap();
        assert_eq!(
            *wood_req.demand.get(&material("wood")).unwrap(),
            100,
            "Wood should be requested for second tier."
        );
    }

    #[test]
    fn test_process_allocation_full_satisfaction() {
        let registry = create_test_registry();
        let manager = PopulationManager::new(10, registry); // Needs 10 Grain

        // Mock the AllocationEngine granting exactly what was requested as u32
        let mut granted = HashMap::new();
        granted.insert(material("grain"), 10);

        let result = manager.process_allocation(Some(&granted));

        assert_eq!(result.satisfaction_percent, 1.0);
        assert!(result.missing_resources.is_empty());
    }

    #[test]
    fn test_process_allocation_partial_satisfaction_smooth_gradient() {
        let registry = create_test_registry();
        let manager = PopulationManager::new(100, registry);
        // Total needs across all tiers: 100 Grain + 100 Wood = 200 units

        // Mock the AllocationEngine granting partial resources
        let mut granted = HashMap::new();
        granted.insert(material("grain"), 100);
        // Wood is completely missing (0 granted)

        let result = manager.process_allocation(Some(&granted));

        // 100 units granted out of 200 needed = 50% satisfaction
        assert_eq!(result.satisfaction_percent, 0.5);
        assert_eq!(result.missing_resources, vec![material("wood")]);

        // Grain is fully satisfied, while wood is missing.
        assert!(result.missing_resources.contains(&material("wood")));
    }

    #[test]
    fn test_process_allocation_zero_population() {
        let registry = create_test_registry();
        let manager = PopulationManager::new(0, registry);

        let granted = HashMap::new();

        let result = manager.process_allocation(Some(&granted));

        assert_eq!(
            result.satisfaction_percent, 1.0,
            "Ghost towns have no demands and are always satisfied."
        );
        assert!(result.missing_resources.is_empty());
    }
}
