mod common;

use common::material;
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::SettlementId;
use simulation_core::settlement::{NeedRegistry, NeedTier, Settlement, start::SettlementStart};
use simulation_core::simulation::Simulation;
use simulation_core::world::terrain::area::Area;
use simulation_core::world::{Map, Province, World};
use std::collections::HashMap;
use std::sync::Arc;

fn needs() -> Arc<NeedRegistry> {
    Arc::new(
        NeedRegistry::from_toml(
            include_str!("../../settlement_needs.toml"),
            ResourceCatalog::standard(),
        )
        .unwrap(),
    )
}

fn world() -> World {
    World::new(
        Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![1; 2]),
        vec![Province::new(1)],
    )
}

#[test]
fn founding_loads_explicit_product_stock_and_validates_storage_capacity() {
    let resources = ResourceCatalog::standard();
    let profile = SettlementStart::from_toml(
        include_str!("../../settlement_start.toml"),
        resources,
        needs(),
    )
    .unwrap();
    let mut world = world();
    let id = world.found_settlement(1, None, &profile).unwrap();
    let settlement = world.settlement(id).unwrap();
    assert_eq!(settlement.population(), 100);
    assert_eq!(settlement.gold(), 5_000);
    let owner = world.settlement_owner(id).unwrap();
    assert_eq!(world.nation(owner).unwrap().treasury(), 0);
    assert_eq!(settlement.inventory().capacity(), 100_000);
    assert_eq!(settlement.inventory().amount(material("wood")), 16_000);
    assert_eq!(settlement.inventory().amount(material("stone")), 8_000);
    assert_eq!(settlement.inventory().amount(material("grain")), 10_000);
    assert_eq!(settlement.inventory().amount(material("bread")), 16_000);
    assert_eq!(settlement.inventory().amount(material("meat")), 2_000);
    assert_eq!(settlement.inventory().total_amount(), 52_000);
    assert!(
        SettlementStart::from_toml(
            &include_str!("../../settlement_start.toml").replace("100000", "51999"),
            resources,
            needs(),
        )
        .is_err()
    );
}

#[test]
fn population_thresholds_unlock_products_and_earlier_needs_accumulate() {
    let registry = needs();
    for (population, expected) in [
        (0, 0),
        (1, 1),
        (249, 1),
        (250, 2),
        (499, 2),
        (500, 3),
        (749, 3),
        (750, 4),
        (899, 4),
        (900, 5),
        (999, 5),
        (1000, 6),
        (1001, 6),
    ] {
        assert_eq!(registry.get_active_tiers(population).count(), expected);
    }
    let lower = Settlement::new(SettlementId(1), 100_000, 99, registry.clone());
    assert_eq!(lower.needs_per_turn().len(), 2);
    assert_eq!(lower.needs_per_turn()[&material("wood")], 990);
    let settlement = Settlement::new(SettlementId(1), 100_000, 500, registry.clone());
    let demand = settlement.needs_per_turn();
    assert_eq!(demand[&material("meat")], 5_000);
    assert_eq!(demand[&material("bread")], 5_000);
    assert_eq!(demand[&material("wood")], 5_000);
    assert_eq!(demand[&material("beer")], 2_500);
    assert_eq!(demand[&material("fish")], 5_000);
    let higher = Settlement::new(SettlementId(2), 100_000, 1000, registry);
    let demand = higher.needs_per_turn();
    for (resource, units) in [
        ("wood", 10_000),
        ("beer", 5_000),
        ("tools", 5_000),
        ("furniture", 5_000),
        ("meat", 10_000),
        ("bread", 10_000),
        ("fish", 10_000),
        ("smoked_fish", 5_000),
        ("dates", 5_000),
        ("date_syrup", 5_000),
    ] {
        assert_eq!(demand[&material(resource)], units);
    }
    assert!(!demand.contains_key(&material("monument_components")));
}

#[test]
fn configured_product_needs_validate_thresholds_products_and_rates() {
    let resources = ResourceCatalog::standard();
    let configured = include_str!("../../settlement_needs.toml");
    for invalid in [
        configured.replace("min_population = 500", "min_population = 250"),
        configured.replace("wood = 10", "wood = 0"),
        configured.replace("wood = 10", "unknown_product = 10"),
        configured.replace("inventory_units_per_resident_per_turn", "materials"),
        format!("food_units_per_person = 100\n{configured}"),
    ] {
        assert!(NeedRegistry::from_toml(&invalid, resources).is_err());
    }
}

#[test]
fn both_registry_sources_report_product_demand_above_the_inventory_limit() {
    let wood = material("wood");
    let configured = NeedRegistry::from_toml(
        "[[tiers]]\nmin_population = 1\ninventory_units_per_resident_per_turn = { wood = 4294967295 }",
        ResourceCatalog::standard(),
    )
    .unwrap();
    let constructed = NeedRegistry::new(vec![NeedTier {
        min_population: 1,
        needs_per_capita: HashMap::from([(wood.clone(), u32::MAX)]),
    }]);
    for registry in [configured, constructed] {
        let id = SettlementId(1);
        let mut settlement = Settlement::new(id, u32::MAX, 2, Arc::new(registry));
        settlement.deposit(wood.clone(), u32::MAX);
        let mut world = world();
        world.add_settlement(1, settlement).unwrap();
        let mut simulation = Simulation::new(world).unwrap();
        let turn = simulation.step().unwrap();
        let report = &turn.settlements[&id];
        assert_eq!(
            report.inventory.population_consumed[&wood],
            u64::from(u32::MAX)
        );
        assert_eq!(report.consumption.missing_resources, vec![wood.clone()]);
        assert_eq!(report.consumption.satisfaction_percent, 0.5);
        assert!(report.inventory.is_balanced());
    }
}

#[test]
fn a_product_shortage_leaves_other_products_in_stock() {
    let id = SettlementId(1);
    let mut settlement = Settlement::new(id, 100_000, 120, needs());
    for (resource, units) in [
        ("grain", 9_000),
        ("bread", 1_000),
        ("fish", 5_000),
        ("wood", 2_400),
        ("beer", 600),
    ] {
        settlement.deposit(material(resource), units);
    }
    let mut world = world();
    world.add_settlement(1, settlement).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let turn = simulation.step().unwrap();
    let report = &turn.settlements[&id];
    assert_eq!(
        report.consumption.missing_resources,
        vec![material("bread")]
    );
    assert_eq!(
        report.inventory.population_consumed[&material("bread")],
        1_000
    );
    assert_eq!(report.inventory.closing_stock[&material("fish")], 5_000);
    assert!(
        !report
            .inventory
            .population_consumed
            .contains_key(&material("fish"))
    );
    assert!(report.inventory.is_balanced());
    let observation = simulation.observe(id).unwrap();
    let last = observation.last_turn.unwrap();
    let required = last.population_required.unwrap();
    assert_eq!(required, report.consumption.required);
    assert!(required[&material("bread")] > last.population_consumed[&material("bread")]);
    assert_eq!(observation.workforce.available, 120);
}

#[test]
fn a_settlement_founded_in_a_nation_joins_it_at_its_own_capital() {
    use simulation_core::world::Position;
    let profile = SettlementStart::from_toml(
        include_str!("../../settlement_start.toml"),
        ResourceCatalog::standard(),
        needs(),
    )
    .unwrap();
    let mut world = World::new(
        Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![1, 2, 3]),
        vec![Province::new(1), Province::new(2), Province::new(3)],
    );
    let first = world.found_settlement(1, None, &profile).unwrap();
    let nation = world.settlement_owner(first).unwrap();
    let capital = Position { x: 1, y: 0 };
    let second = world
        .found_settlement_in_nation(nation, 2, Some(capital), &profile)
        .unwrap();
    assert_eq!(world.settlement_owner(second), Some(nation));
    assert_eq!(
        world.nation_settlements(nation).unwrap(),
        vec![first, second]
    );
    assert_eq!(world.settlement(second).unwrap().capital(), Some(capital));
    assert_eq!(world.settlement(second).unwrap().population(), 100);
    // A nation that does not exist is refused.
    let missing = simulation_core::ids::NationId(9);
    assert!(
        world
            .found_settlement_in_nation(missing, 3, None, &profile)
            .is_err()
    );
}
