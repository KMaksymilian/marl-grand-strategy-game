mod common;

use common::material;
use simulation_core::buildings::{Building, catalog::BuildingCatalog};
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::{BuildingId, BuildingTypeId, SettlementId};
use simulation_core::settlement::{Settlement, turn_report::MaterialTotals};
use simulation_core::simulation::{
    ActionEffect, ActionError, ActionOutcome, SettlementAction, SettlementDecision, Simulation,
    SimulationTurnReport,
};
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::{Map, Position, Province, World, terrain::area::Area};
use std::sync::Arc;

const OWNER: SettlementId = SettlementId(1);
const FIRST: BuildingId = BuildingId(0);
const SECOND: BuildingId = BuildingId(1);

fn bundled_catalog() -> BuildingCatalog {
    BuildingCatalog::from_toml(
        include_str!("../../buildings.toml"),
        ResourceCatalog::standard(),
    )
    .unwrap()
}

fn scenario(
    catalog: BuildingCatalog,
    buildings: &[(&str, f32)],
    stock: &[(&str, u32)],
    population: u32,
) -> Simulation {
    let width = buildings.len() + 1;
    let map = Map::new(width, 1, vec![Area::new(0.5, 0.45); width], vec![1; width]);
    let mut world = World::new(map, vec![Province::new(1)]);
    world.set_building_catalog(catalog);
    let mut settlement = Settlement::new(OWNER, 1_000_000, population, Arc::default());
    for &(id, quantity) in stock {
        settlement.deposit(material(id), quantity);
    }
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, settlement)
        .unwrap();

    let mut finder = PathFinder::new(width, 1);
    for (index, &(id, load)) in buildings.iter().enumerate() {
        let mut building = Building::new(
            BuildingId(index as u32),
            Position {
                x: (index + 1) as i32,
                y: 0,
            },
            world.building_catalog().get_blueprint(id).unwrap(),
        );
        building.set_target_load(load).unwrap();
        world.add_building(OWNER, building, &mut finder).unwrap();
    }
    Simulation::new(world).unwrap()
}

fn amount(totals: &MaterialTotals, id: &str) -> u64 {
    totals.get(&material(id)).copied().unwrap_or_default()
}

fn select(building_id: BuildingId, recipe_id: &str) -> SettlementAction {
    SettlementAction::SetBuildingRecipe {
        building_id,
        recipe_id: recipe_id.into(),
    }
}

fn queue(simulation: &mut Simulation, actions: Vec<SettlementAction>) {
    simulation
        .queue_decision(SettlementDecision::new(OWNER, actions))
        .unwrap();
}

fn step(simulation: &mut Simulation) -> SimulationTurnReport {
    let report = simulation.step().unwrap();
    assert!(report.settlements[&OWNER].inventory.is_balanced());
    report
}

#[test]
fn agent_observes_recipes_and_unselected_building_is_idle_even_with_full_stock() {
    let mut simulation = scenario(
        bundled_catalog(),
        &[("builder", 1.0)],
        &[("stone_bricks", 5_000), ("bricks", 5_000)],
        25,
    );
    let observation = simulation.observe(OWNER).unwrap();
    let blueprint = observation
        .building_types
        .iter()
        .find(|building| building.building_type == BuildingTypeId::new("builder"))
        .unwrap();
    assert_eq!(
        blueprint
            .recipes
            .iter()
            .map(|recipe| recipe.id.as_deref())
            .collect::<Vec<_>>(),
        [Some("stone_bricks"), Some("bricks"), Some("mixed")]
    );
    assert_eq!(
        blueprint.recipes[0].inputs[&material("stone_bricks")],
        5_000
    );
    assert_eq!(
        blueprint.recipes[0].outputs[&material("fortification_components")],
        2_500
    );
    assert_eq!(observation.buildings[0].selected_recipe_id, None);

    let report = step(&mut simulation);
    let inventory = &report.settlements[&OWNER].inventory;
    assert_eq!(amount(&inventory.production_consumed, "stone_bricks"), 0);
    assert_eq!(amount(&inventory.production_consumed, "bricks"), 0);
    assert_eq!(amount(&inventory.produced, "fortification_components"), 0);
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0].current_workers,
        0
    );
}

#[test]
fn the_agent_can_choose_a_recipe_and_staff_it_in_the_same_decision() {
    let mut simulation = scenario(
        bundled_catalog(),
        &[("builder", 0.0)],
        &[("stone_bricks", 2_500), ("bricks", 2_500)],
        25,
    );
    queue(
        &mut simulation,
        vec![
            select(FIRST, "mixed"),
            SettlementAction::SetBuildingWorkers {
                building_id: FIRST,
                workers: 25,
            },
        ],
    );
    let report = step(&mut simulation);
    assert!(
        report.decisions[0]
            .results
            .iter()
            .all(|result| result.is_applied())
    );
    assert_eq!(
        amount(
            &report.settlements[&OWNER].inventory.produced,
            "fortification_components"
        ),
        2_500
    );
}

#[test]
fn selected_recipe_persists_and_never_falls_back_to_another_recipe() {
    let mut simulation = scenario(
        bundled_catalog(),
        &[("builder", 1.0)],
        &[("stone_bricks", 2_101), ("bricks", 5_000)],
        25,
    );
    // Load the command through the agent-facing JSON contract.
    let decision = SettlementDecision::from_json(
        r#"{"settlement_id":1,"actions":[{"type":"set_building_recipe","building_id":0,"recipe_id":"stone_bricks"}]}"#,
    )
    .unwrap();
    assert_eq!(
        SettlementDecision::from_json(&decision.to_json()).unwrap(),
        decision
    );
    simulation.queue_decision(decision).unwrap();

    let first = step(&mut simulation);
    assert_eq!(
        first.decisions[0].results[0].outcome,
        ActionOutcome::Applied {
            effect: ActionEffect::BuildingRecipeSet {
                building_id: FIRST,
                recipe_id: "stone_bricks".into(),
            },
        }
    );
    let inventory = &first.settlements[&OWNER].inventory;
    assert_eq!(
        amount(&inventory.production_consumed, "stone_bricks"),
        2_101
    );
    assert_eq!(amount(&inventory.production_consumed, "bricks"), 0);
    assert_eq!(
        amount(&inventory.produced, "fortification_components"),
        1_050
    );
    assert_eq!(amount(&inventory.closing_stock, "bricks"), 5_000);

    let next = step(&mut simulation);
    let inventory = &next.settlements[&OWNER].inventory;
    assert_eq!(amount(&inventory.production_consumed, "bricks"), 0);
    assert_eq!(amount(&inventory.produced, "fortification_components"), 0);
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("stone_bricks")
    );

    queue(&mut simulation, vec![select(FIRST, "bricks")]);
    let switched = step(&mut simulation);
    let inventory = &switched.settlements[&OWNER].inventory;
    assert_eq!(amount(&inventory.production_consumed, "bricks"), 5_000);
    assert_eq!(
        amount(&inventory.produced, "fortification_components"),
        2_500
    );
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("bricks")
    );
}

#[test]
fn invalid_choice_leaves_state_unchanged_and_each_builder_has_its_own_recipe() {
    let mut simulation = scenario(
        bundled_catalog(),
        &[("builder", 1.0), ("builder", 1.0)],
        &[("stone_bricks", 5_000), ("bricks", 5_000)],
        50,
    );
    queue(
        &mut simulation,
        vec![
            select(FIRST, "does_not_exist"),
            select(FIRST, "stone_bricks"),
            select(SECOND, "bricks"),
            select(FIRST, "mixed"),
        ],
    );
    let report = step(&mut simulation);
    let results = &report.decisions[0].results;
    assert_eq!(
        results[0].outcome,
        ActionOutcome::Rejected {
            error: ActionError::UnknownRecipe {
                building_id: FIRST,
                recipe_id: "does_not_exist".into(),
            },
        }
    );
    assert!(results[1].is_applied());
    assert!(results[2].is_applied());
    assert_eq!(
        results[3].outcome,
        ActionOutcome::Rejected {
            error: ActionError::Conflict { with_index: 1 },
        }
    );
    let inventory = &report.settlements[&OWNER].inventory;
    assert_eq!(
        amount(&inventory.production_consumed, "stone_bricks"),
        5_000
    );
    assert_eq!(amount(&inventory.production_consumed, "bricks"), 5_000);
    assert_eq!(
        amount(&inventory.produced, "fortification_components"),
        5_000
    );

    let observation = simulation.observe(OWNER).unwrap();
    assert_eq!(
        observation.buildings[0].selected_recipe_id.as_deref(),
        Some("stone_bricks")
    );
    assert_eq!(
        observation.buildings[1].selected_recipe_id.as_deref(),
        Some("bricks")
    );

    queue(&mut simulation, vec![select(FIRST, "still_invalid")]);
    let report = step(&mut simulation);
    assert!(matches!(
        report.decisions[0].results[0].outcome,
        ActionOutcome::Rejected { .. }
    ));
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("stone_bricks")
    );
}

const CUSTOM_BUILDINGS: &str = r#"
[[buildings]]
id = "workshop"
name = "Workshop"
tier = 4
max_workers = 40
build_turns = 1
cost = {}
behaviors = [{ type = "production", recipes = [{ id = "default", inputs = { wood = 100 }, outputs = { planks = 31 } }] }]

[[buildings]]
id = "flexible_workshop"
name = "Flexible workshop"
tier = 4
max_workers = 12
build_turns = 1
cost = {}
behaviors = [{ type = "production", recipes = [
  { id = "wooden", inputs = { wood = 12 }, outputs = { planks = 12 } },
  { id = "stone", inputs = { stone = 12 }, outputs = { stone_bricks = 12 } }
] }]

[[buildings]]
id = "larger_workshop"
name = "Larger workshop"
tier = 4
max_workers = 80
build_turns = 2
cost = {}
behaviors = [{ type = "production", recipes = [{ id = "large", inputs = { wood = 80 }, outputs = { planks = 80 } }] }]
"#;

fn custom_catalog() -> BuildingCatalog {
    BuildingCatalog::from_toml(CUSTOM_BUILDINGS, ResourceCatalog::standard()).unwrap()
}

#[test]
fn tiers_are_metadata_and_full_turn_amounts_scale_by_staff_and_actual_inputs() {
    let catalog = custom_catalog();
    let workshop = catalog.get_blueprint("workshop").unwrap();
    assert_eq!(workshop.tier(), 4);
    assert_eq!(workshop.max_workers(), 40);
    let larger = catalog.get_blueprint("larger_workshop").unwrap();
    assert_eq!(larger.tier(), 4);
    assert_eq!(larger.max_workers(), 80);
    assert_eq!(larger.construction_cost().turn_cost, 2);

    let mut simulation = scenario(catalog, &[("workshop", 0.5)], &[("wood", 5_301)], 40);
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("default")
    );
    let first = step(&mut simulation);
    let inventory = &first.settlements[&OWNER].inventory;
    assert_eq!(amount(&inventory.production_consumed, "wood"), 5_000);
    assert_eq!(amount(&inventory.produced, "planks"), 1_550);
    assert_eq!(amount(&inventory.closing_stock, "wood"), 301);

    let second = step(&mut simulation);
    let inventory = &second.settlements[&OWNER].inventory;
    assert_eq!(amount(&inventory.production_consumed, "wood"), 301);
    assert_eq!(amount(&inventory.produced, "planks"), 93);
}

#[test]
fn upgrades_reset_recipe_selection_for_the_new_blueprint() {
    let mut simulation = scenario(custom_catalog(), &[("workshop", 1.0)], &[], 40);
    queue(
        &mut simulation,
        vec![SettlementAction::Upgrade {
            building_id: FIRST,
            building_type: BuildingTypeId::new("flexible_workshop"),
        }],
    );
    assert!(step(&mut simulation).decisions[0].results[0].is_applied());
    let upgraded = simulation.observe(OWNER).unwrap();
    assert_eq!(
        upgraded.buildings[0].building_type,
        BuildingTypeId::new("flexible_workshop")
    );
    assert_eq!(upgraded.buildings[0].selected_recipe_id, None);

    queue(&mut simulation, vec![select(FIRST, "stone")]);
    assert!(step(&mut simulation).decisions[0].results[0].is_applied());
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("stone")
    );

    queue(
        &mut simulation,
        vec![SettlementAction::Upgrade {
            building_id: FIRST,
            building_type: BuildingTypeId::new("workshop"),
        }],
    );
    assert!(step(&mut simulation).decisions[0].results[0].is_applied());
    assert_eq!(
        simulation.observe(OWNER).unwrap().buildings[0]
            .selected_recipe_id
            .as_deref(),
        Some("default")
    );
}

#[test]
fn catalog_rejects_ambiguous_or_invalid_recipe_ids() {
    let duplicate = CUSTOM_BUILDINGS.replace(r#"id = "stone", inputs"#, r#"id = "wooden", inputs"#);
    let invalid = CUSTOM_BUILDINGS.replace(
        r#"id = "wooden", inputs"#,
        r#"id = "Wooden Recipe", inputs"#,
    );
    for config in [duplicate, invalid] {
        assert!(BuildingCatalog::from_toml(&config, ResourceCatalog::standard()).is_err());
    }
}

#[test]
fn configured_production_and_stat_modifier_behaviors_coexist() {
    let config = r#"
[[buildings]]
id = "hybrid"
name = "Hybrid"
tier = 9
max_workers = 4
build_turns = 1
cost = {}
behaviors = [
    { type = "stat_modifier", stat = "inventory_capacity", base_amount = 20, per_worker_amount = 0 },
    { type = "production", recipes = [{ id = "make_wood", outputs = { wood = 12 } }] },
]
"#;
    let catalog = BuildingCatalog::from_toml(config, ResourceCatalog::standard()).unwrap();
    let blueprint = catalog.get_blueprint("hybrid").unwrap();
    assert_eq!(blueprint.behaviors().len(), 2);
    assert_eq!(blueprint.recipes()[0].id, "make_wood");
    let mut simulation = scenario(catalog, &[("hybrid", 1.0)], &[], 4);
    let observation = simulation.observe(OWNER).unwrap();
    assert_eq!(observation.building_types[0].stat_modifiers.len(), 1);
    assert_eq!(
        observation.building_types[0].stat_modifiers[0].base_amount,
        2_000
    );
    assert_eq!(
        amount(
            &step(&mut simulation).settlements[&OWNER].inventory.produced,
            "wood"
        ),
        1_200
    );
}
