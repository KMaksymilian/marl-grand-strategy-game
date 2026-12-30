//! Building state, identity, configuration and read-only views.
mod production;

use crate::spatial::Position;

use super::definition::{BuildingDefinition, ProductionRecipe};
use super::productivity::LocationProductivity;
use crate::economy::ResourceType;
use crate::ids::BuildingId;
use std::collections::HashMap;
use std::sync::Arc;

pub struct ProductionResult {
    pub produced: HashMap<ResourceType, u64>,
    pub unused: HashMap<ResourceType, u32>,
}

/// Identity and runtime state are protected by read accessors and validated commands.
/// ```compile_fail
/// use simulation_core::buildings::Building;
/// fn change_identity(building: &mut Building) {
///     building.instance_id = simulation_core::ids::BuildingId(10);
/// }
/// ```
#[derive(Debug, Clone)]
pub struct Building {
    instance_id: BuildingId,
    position: Position,
    definition: Arc<BuildingDefinition>,
    target_load: f32,
    location_productivity: LocationProductivity,
    is_active: bool,
    current_workers: u32,
    selected_recipe: Option<usize>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LoadError;
impl Building {
    pub fn instance_id(&self) -> BuildingId {
        self.instance_id
    }

    pub fn position(&self) -> Position {
        self.position
    }

    pub fn definition(&self) -> &BuildingDefinition {
        &self.definition
    }

    /// The configured recipe selected for this instance, if any.
    pub fn selected_recipe_id(&self) -> Option<&str> {
        self.selected_recipe().map(|recipe| recipe.id.as_str())
    }

    /// Changes the production recipe for subsequent turns. Unknown IDs leave it unchanged.
    pub fn select_recipe(&mut self, id: &str) -> bool {
        let Some(index) = self
            .definition
            .recipes()
            .iter()
            .position(|recipe| recipe.id == id)
        else {
            return false;
        };
        self.selected_recipe = Some(index);
        true
    }

    fn selected_recipe(&self) -> Option<&ProductionRecipe> {
        self.selected_recipe
            .and_then(|index| self.definition.recipes().get(index))
    }

    pub fn target_load(&self) -> f32 {
        self.target_load
    }

    /// Output multiplier, separate from staffing and recipe input demand.
    pub fn location_productivity(&self) -> f64 {
        self.location_productivity.as_factor()
    }

    pub(crate) fn set_location_productivity(&mut self, productivity: LocationProductivity) {
        self.location_productivity = productivity;
    }

    pub fn is_active(&self) -> bool {
        self.is_active
    }

    pub fn current_workers(&self) -> u32 {
        self.current_workers
    }

    pub fn set_active(&mut self, active: bool) {
        self.is_active = active;
        if !active {
            self.current_workers = 0;
        }
    }

    /// Staff requested at a given load; the same rounding as the turn's labour demand.
    pub fn workers_at_load(max_workers: u32, load: f32) -> u32 {
        (f64::from(max_workers) * f64::from(load)).floor() as u32
    }

    /// Staff target counted against the settlement workforce budget; zero when inactive.
    /// The actual production request may be empty if an alternative recipe is unselected.
    pub fn requested_workers(&self) -> u32 {
        if self.is_active {
            Self::workers_at_load(self.definition.max_workers(), self.target_load)
        } else {
            0
        }
    }

    /// Smallest load that requests exactly `workers` staff, or `None` when
    /// `workers` exceeds `max_workers` or no `f32` load gives that count.
    pub fn load_for_workers(workers: u32, max_workers: u32) -> Option<f32> {
        if workers > max_workers {
            return None;
        }
        if workers == 0 {
            return Some(0.0);
        }
        if workers == max_workers {
            return Some(1.0);
        }
        let mut load = workers as f32 / max_workers as f32;
        while load > 0.0 && Self::workers_at_load(max_workers, load.next_down()) >= workers {
            load = load.next_down();
        }
        while Self::workers_at_load(max_workers, load) < workers {
            load = load.next_up();
        }
        (Self::workers_at_load(max_workers, load) == workers).then_some(load)
    }

    /// Requested fraction of staffing and recipe inputs, in the range 0..=1.
    pub fn set_target_load(&mut self, value: f32) -> Result<(), LoadError> {
        if !value.is_finite() || !(0.0..=1.0).contains(&value) {
            return Err(LoadError);
        }
        self.target_load = value;
        Ok(())
    }

    pub fn new(
        instance_id: BuildingId,
        position: Position,
        definition: Arc<BuildingDefinition>,
    ) -> Self {
        let selected_recipe = (definition.recipes().len() == 1).then_some(0);
        Self {
            instance_id,
            position,
            definition,
            target_load: 0.0,
            location_productivity: LocationProductivity::FULL,
            is_active: true,
            current_workers: 0,
            selected_recipe,
        }
    }

    pub fn upgrade(&mut self, new_definition: Arc<BuildingDefinition>) {
        self.current_workers = self.current_workers.min(new_definition.max_workers());
        self.selected_recipe = (new_definition.recipes().len() == 1).then_some(0);
        self.definition = new_definition;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::buildings::definition::BuildingBehavior;
    use crate::economy::ResourceType;
    use crate::test_support::material;
    use std::collections::HashMap;

    #[test]
    fn every_worker_count_maps_to_a_load_with_exactly_that_staff() {
        for max_workers in 0..=500 {
            for workers in 0..=max_workers {
                let load = Building::load_for_workers(workers, max_workers).unwrap();
                assert!((0.0..=1.0).contains(&load));
                assert_eq!(
                    Building::workers_at_load(max_workers, load),
                    workers,
                    "{workers}/{max_workers}"
                );
            }
            assert_eq!(
                Building::load_for_workers(max_workers + 1, max_workers),
                None
            );
        }
    }

    #[test]
    fn worker_counts_stay_exact_up_to_the_definition_limit() {
        let max = BuildingDefinition::MAX_WORKERS;
        let sampled = (0..=max)
            .step_by(9_973)
            .chain(max - 2_000..=max)
            .chain(0..=2_000);
        for workers in sampled {
            let load = Building::load_for_workers(workers, max)
                .unwrap_or_else(|| panic!("{workers}/{max} has no exact load"));
            assert_eq!(Building::workers_at_load(max, load), workers);
        }
    }

    #[test]
    fn inactive_buildings_request_no_workers() {
        let def = create_test_def("staffed", 4, vec![]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        building.set_target_load(1.0).unwrap();
        assert_eq!(building.requested_workers(), 4);
        building.set_active(false);
        assert_eq!(building.requested_workers(), 0);
        assert!(building.calculate_demand().is_empty());
    }

    #[test]
    fn worker_load_is_what_the_building_requests_as_labour() {
        let def = create_test_def("staffed", 7, vec![]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        for workers in 0..=7 {
            building
                .set_target_load(Building::load_for_workers(workers, 7).unwrap())
                .unwrap();
            let labour = building
                .calculate_demand()
                .get(&ResourceType::Labour)
                .copied();
            assert_eq!(labour.unwrap_or(0), workers);
        }
    }

    #[test]
    fn repeated_inputs_are_aggregated_before_consumption() {
        let def = create_test_def(
            "repeated",
            1,
            vec![BuildingBehavior::production(
                vec![(material("wood"), 1), (material("wood"), 1)],
                vec![(material("stone"), 2)],
            )],
        );
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        let grants = HashMap::from([(ResourceType::Labour, 1), (material("wood"), 1)]);
        let result = building.produce_from_grants(
            Some(&grants),
            Default::default(),
            &[],
            &Default::default(),
        );
        assert_eq!(result.produced[&material("stone")], 1);
        assert_eq!(result.unused[&material("wood")], 0);
    }

    #[test]
    fn fractional_input_costs_never_exceed_remaining_grants() {
        let def = create_test_def(
            "fractional",
            3,
            vec![BuildingBehavior::production(
                vec![(material("wood"), 7), (material("grain"), 3)],
                vec![(material("stone"), 9)],
            )],
        );
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        let grants = HashMap::from([
            (ResourceType::Labour, 1),
            (material("wood"), 3),
            (material("grain"), 1),
        ]);
        let result = building.produce_from_grants(
            Some(&grants),
            Default::default(),
            &[],
            &Default::default(),
        );
        assert_eq!(result.produced[&material("stone")], 3);
        assert_eq!(result.unused[&material("wood")], 0);
        assert_eq!(result.unused[&material("grain")], 0);
    }

    #[test]
    fn large_recipe_is_resolved_without_float_rounding() {
        let amount = 16_777_219;
        let def = create_test_def(
            "large",
            1,
            vec![BuildingBehavior::production(
                vec![(material("wood"), amount)],
                vec![(material("stone"), amount)],
            )],
        );
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        let grants = HashMap::from([(ResourceType::Labour, 1), (material("wood"), amount)]);
        let result = building.produce_from_grants(
            Some(&grants),
            Default::default(),
            &[],
            &Default::default(),
        );
        assert_eq!(result.produced[&material("stone")], u64::from(amount));
        assert_eq!(result.unused[&material("wood")], 0);
    }

    fn create_test_def(
        id: &str,
        max_workers: u32,
        behaviors: Vec<BuildingBehavior>,
    ) -> Arc<BuildingDefinition> {
        Arc::new(
            BuildingDefinition::new(
                id.to_string(),
                "Test Building".to_string(),
                1,
                max_workers,
                behaviors,
                Default::default(),
            )
            .unwrap(),
        )
    }

    #[test]
    fn test_building_initialization() {
        let def = create_test_def("house", 5, vec![]);
        let building = Building::new(BuildingId(1), Position { x: 10, y: 15 }, def.clone());

        assert_eq!(building.instance_id, BuildingId(1));
        assert_eq!(building.position, Position { x: 10, y: 15 });

        assert_eq!(
            building.current_workers, 0,
            "New building should not have assigned workers."
        );
        assert!(building.is_active, "New building should be active.");
        assert!(Arc::ptr_eq(&building.definition, &def));
    }

    #[test]
    fn test_building_upgrade() {
        let def_t1 = create_test_def("lumber_t1", 5, vec![]);
        let def_t2 = create_test_def("lumber_t2", 10, vec![]);

        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def_t1.clone());

        building.upgrade(def_t2.clone());

        assert!(
            Arc::ptr_eq(&building.definition, &def_t2),
            "Ref should point at the tier 2 building."
        );
        assert!(!Arc::ptr_eq(&building.definition, &def_t1));
    }

    #[test]
    fn test_resolve_allocation_no_workers_no_production() {
        let behavior = BuildingBehavior::production(vec![], vec![(material("wood"), 10)]);
        let def = create_test_def("free_wood", 5, vec![behavior]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);

        // We do not grant Labour, only raw materials
        let mut granted = HashMap::new();
        granted.insert(material("wood"), 50);

        let result = building.produce_from_grants(
            Some(&granted),
            Default::default(),
            &[],
            &Default::default(),
        );

        assert!(
            result.produced.is_empty(),
            "Building without workers should not produce anything."
        );
        assert_eq!(
            *result.unused.get(&material("wood")).unwrap_or(&0),
            50,
            "All granted resources should be returned as unused."
        );
        assert_eq!(building.current_workers, 0);
    }

    #[test]
    fn test_resolve_allocation_inactive_building() {
        let behavior = BuildingBehavior::production(vec![], vec![(material("wood"), 10)]);
        let def = create_test_def("free_wood", 5, vec![behavior]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);
        building.is_active = false;

        let mut granted = HashMap::new();
        granted.insert(ResourceType::Labour, 5); // Attempt to assign workers
        granted.insert(material("wood"), 20);

        let result = building.produce_from_grants(
            Some(&granted),
            Default::default(),
            &[],
            &Default::default(),
        );

        assert!(
            result.produced.is_empty(),
            "Inactive building should not produce anything."
        );
        assert_eq!(
            *result.unused.get(&material("wood")).unwrap_or(&0),
            20,
            "Inactive building should return all granted material resources."
        );
        assert!(
            !result.unused.contains_key(&ResourceType::Labour),
            "Labour should not be returned as unused material, even if inactive."
        );
        assert_eq!(
            building.current_workers, 0,
            "Inactive building should reject workers."
        );
    }

    #[test]
    fn test_resolve_allocation_full_efficiency() {
        let behavior = BuildingBehavior::production(
            vec![(material("wood"), 10)],
            vec![(material("stone"), 20)],
        );
        let def = create_test_def("stone_maker", 10, vec![behavior]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);

        // AllocationEngine provides full labor and resources
        let mut granted = HashMap::new();
        granted.insert(ResourceType::Labour, 10);
        granted.insert(material("wood"), 10);

        let result = building.produce_from_grants(
            Some(&granted),
            Default::default(),
            &[],
            &Default::default(),
        );

        assert_eq!(building.current_workers, 10);
        assert_eq!(*result.produced.get(&material("stone")).unwrap_or(&0), 20);
        assert_eq!(
            *result.unused.get(&material("wood")).unwrap_or(&0),
            0,
            "All wood should be consumed."
        );
    }

    #[test]
    fn test_resolve_allocation_partial_efficiency() {
        let behavior = BuildingBehavior::production(
            vec![(material("wood"), 20)],
            vec![(material("stone"), 40)],
        );
        let def = create_test_def("stone_maker", 10, vec![behavior]);
        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);

        // Grant only 50% of required workforce (5/10) and more wood than needed for 50% efficiency
        let mut granted = HashMap::new();
        granted.insert(ResourceType::Labour, 5);
        granted.insert(material("wood"), 15);

        let result = building.produce_from_grants(
            Some(&granted),
            Default::default(),
            &[],
            &Default::default(),
        );

        assert_eq!(building.current_workers, 5);
        assert_eq!(
            *result.produced.get(&material("stone")).unwrap_or(&0),
            20,
            "Should only produce 50% of max capacity."
        );
        assert_eq!(
            *result.unused.get(&material("wood")).unwrap_or(&0),
            5,
            "Should return 5 leftover wood out of the 15 granted."
        );
    }

    #[test]
    fn test_resolve_allocation_fractional_production_with_bottleneck() {
        let behavior = BuildingBehavior::production(
            vec![(material("wood"), 10), (material("grain"), 5)],
            vec![(material("stone"), 20)],
        );

        let def = Arc::new(
            BuildingDefinition::new(
                "demanding_maker".to_string(),
                "Test Building".to_string(),
                1,
                10,
                vec![behavior],
                Default::default(),
            )
            .unwrap(),
        );

        let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, def);

        // Workers = 100%
        // Wood = 100% (10 granted / 10 needed)
        // Grain = 40% (2 granted / 5 needed) -> Bottleneck is 0.4
        let mut granted = HashMap::new();
        granted.insert(ResourceType::Labour, 10);
        granted.insert(material("wood"), 10);
        granted.insert(material("grain"), 2);

        let result = building.produce_from_grants(
            Some(&granted),
            Default::default(),
            &[],
            &Default::default(),
        );

        assert_eq!(building.current_workers, 10);

        // 1. Produced Stone should be 40% of 20 = 8.0
        assert_eq!(*result.produced.get(&material("stone")).unwrap_or(&0), 8);

        // 2. Consumed Grain is 2.0 (100% of granted). Unused = 0.0.
        assert_eq!(*result.unused.get(&material("grain")).unwrap_or(&0), 0);

        // 3. Consumed Wood is 4.0 (40% of needed). Unused = 10.0 - 4.0 = 6.0.
        assert_eq!(*result.unused.get(&material("wood")).unwrap_or(&0), 6);
    }
}
