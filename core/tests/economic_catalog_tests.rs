mod common;

use common::material;
use simulation_core::buildings::{Building, catalog::BuildingCatalog};
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::{BuildingId, SettlementId};
use simulation_core::settlement::{Settlement, turn_report::InventoryTurnReport};
use simulation_core::simulation::Simulation;
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::terrain::area::Area;
use simulation_core::world::{Map, Position, Province, World};
use std::sync::Arc;

const SETTLEMENT: SettlementId = SettlementId(1);
const GRASSLAND: Area = Area {
    elevation_val: 0.5,
    moisture_val: 0.45,
};
const FOREST: Area = Area {
    elevation_val: 0.5,
    moisture_val: 0.55,
};

fn catalog() -> BuildingCatalog {
    BuildingCatalog::from_toml(
        include_str!("../../buildings.toml"),
        ResourceCatalog::standard(),
    )
    .unwrap()
}

fn produce(buildings: &[(&str, Area)], stock: &[(&str, u32)]) -> InventoryTurnReport {
    let terrain = std::iter::once(GRASSLAND)
        .chain(buildings.iter().map(|(_, biome)| *biome))
        .collect::<Vec<_>>();
    let width = terrain.len();
    let map = Map::new(width, 1, terrain, vec![1; width]);
    let mut world = World::new(map, vec![Province::new(1)]);
    world.set_building_catalog(catalog());
    let mut settlement = Settlement::new(
        SETTLEMENT,
        1_000_000,
        25 * buildings.len() as u32,
        Arc::default(),
    );
    for &(id, quantity) in stock {
        settlement.deposit(material(id), quantity);
    }
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, settlement)
        .unwrap();

    let mut finder = PathFinder::new(width, 1);
    for (index, (id, _)) in buildings.iter().enumerate() {
        let definition = world.building_catalog().get_blueprint(id).unwrap();
        let mut building = Building::new(
            BuildingId(index as u32),
            Position {
                x: (index + 1) as i32,
                y: 0,
            },
            definition,
        );
        building.set_target_load(1.0).unwrap();
        world
            .add_building(SETTLEMENT, building, &mut finder)
            .unwrap();
    }

    let mut simulation = Simulation::new(world).unwrap();
    let report = simulation
        .step()
        .unwrap()
        .settlements
        .remove(&SETTLEMENT)
        .unwrap()
        .inventory;
    assert!(report.is_balanced());
    report
}

#[test]
fn economic_blueprints_define_staff_cost_and_full_turn_recipes() {
    let catalog = catalog();
    let mut counts = [0; 3];
    for id in catalog.ids() {
        let blueprint = catalog.get_blueprint(id).unwrap();
        if blueprint.recipes().is_empty() {
            continue; // passive behaviors have no production recipe
        }
        let tier_index = usize::from(blueprint.tier() - 1);
        counts[tier_index] += 1;
        assert_eq!(blueprint.max_workers(), 25, "{id}");
        assert_eq!(
            blueprint.construction_cost().turn_cost,
            [3, 5, 8][tier_index],
            "{id}"
        );
    }
    assert_eq!(counts, [13, 10, 4]);

    let plantation = catalog.get_blueprint("plantation").unwrap();
    assert_eq!(
        plantation.construction_cost().needed_resources[&material("wood")],
        20_000
    );
    let mine = catalog.get_blueprint("mine_iron_ore").unwrap();
    assert_eq!(mine.required_deposit(), Some(material("iron_ore")));
    assert_eq!(mine.recipes()[0].outputs, [(material("iron_ore"), 10_000)]);

    let sawmill = catalog.get_blueprint("sawmill").unwrap();
    assert_eq!(sawmill.recipes()[0].inputs, [(material("wood"), 15_000)]);
    assert_eq!(sawmill.recipes()[0].outputs, [(material("planks"), 10_000)]);
    let builder = catalog.get_blueprint("builder").unwrap();
    assert_eq!(
        builder
            .recipes()
            .iter()
            .map(|recipe| recipe.id.as_str())
            .collect::<Vec<_>>(),
        ["stone_bricks", "bricks", "mixed"]
    );
    assert_eq!(
        builder.recipes()[0].inputs,
        [(material("stone_bricks"), 5_000)]
    );
    assert_eq!(
        builder.recipes()[0].outputs,
        [(material("fortification_components"), 2_500)]
    );
}

#[test]
fn configured_material_quantities_must_fit_the_material_unit_scale() {
    let source = include_str!("../../buildings.toml");
    for quantity in [
        "wood = 200",
        "grain = 100",
        "base_amount = 2000",
        "base_amount = 400",
        "base_amount = 800",
        "base_amount = 2000, per_worker_amount = 0",
    ] {
        let (prefix, _) = quantity.rsplit_once(" = ").unwrap();
        let invalid = format!("{prefix} = 42949673");
        let result = BuildingCatalog::from_toml(
            &source.replacen(quantity, &invalid, 1),
            ResourceCatalog::standard(),
        );
        assert!(
            result
                .err()
                .is_some_and(|error| error.to_string().contains("material unit limit")),
            "{invalid}"
        );
    }
}

#[test]
fn plantations_use_their_tile_efficiency_and_production_totals_add_up() {
    for (sites, expected) in [
        (vec![("plantation", GRASSLAND)], 10_000),
        (vec![("plantation", FOREST)], 7_500),
        (
            vec![("plantation", GRASSLAND), ("plantation", FOREST)],
            17_500,
        ),
    ] {
        let report = produce(&sites, &[]);
        assert_eq!(report.produced[&material("grain")], expected);
        assert!(report.production_consumed.is_empty());
    }
}

#[test]
fn sawmill_and_steelworks_execute_full_turn_recipes() {
    let report = produce(
        &[("sawmill", GRASSLAND), ("steelworks", FOREST)],
        &[("wood", 15_000), ("coal", 5_000), ("iron_ore", 5_000)],
    );
    assert_eq!(report.produced[&material("planks")], 10_000);
    assert_eq!(report.produced[&material("steel")], 5_000);
    for (input, expected) in [("wood", 15_000), ("coal", 5_000), ("iron_ore", 5_000)] {
        assert_eq!(report.production_consumed[&material(input)], expected);
    }
}

#[test]
fn charcoal_kiln_scales_by_available_inputs_without_rounding_to_full_cycles() {
    for (wood, expected_coal, wood_consumed, wood_remaining) in [
        (9_999, 4_999, 9_999, 0),
        (10_000, 5_000, 10_000, 0),
        (10_002, 5_000, 10_000, 2),
    ] {
        let report = produce(&[("charcoal_kiln", GRASSLAND)], &[("wood", wood)]);
        assert_eq!(report.produced[&material("coal")], expected_coal);
        assert_eq!(report.production_consumed[&material("wood")], wood_consumed);
        assert_eq!(
            report
                .closing_stock
                .get(&material("wood"))
                .copied()
                .unwrap_or_default(),
            wood_remaining
        );
    }
}

#[test]
fn an_unselected_builder_has_no_automatic_production() {
    let report = produce(
        &[("builder", GRASSLAND)],
        &[("stone_bricks", 5_000), ("bricks", 5_000)],
    );
    assert!(report.produced.is_empty());
    assert!(report.production_consumed.is_empty());
    assert_eq!(report.closing_stock[&material("stone_bricks")], 5_000);
    assert_eq!(report.closing_stock[&material("bricks")], 5_000);
}
