//! Decree effects applied by the economy (gameplay specification §7 and §9):
//! production changes, the siege penalty, construction costs, food rationing,
//! caravan speed and the Military Levy.
mod common;
use common::material;
use simulation_core::buildings::Building;
use simulation_core::buildings::catalog::BuildingCatalog;
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::{BuildingId, NationId, SettlementId};
use simulation_core::nation::decree::DecreeId;
use simulation_core::settlement::Settlement;
use simulation_core::simulation::{NationAction, NationDecision, Simulation, SimulationTurnReport};
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::terrain::area::Area;
use simulation_core::world::{Map, Position, Province, World};
use std::sync::Arc;

const HOME: SettlementId = SettlementId(1);
const NATION: NationId = NationId(0);
const FARM: BuildingId = BuildingId(1);

fn catalog() -> BuildingCatalog {
    BuildingCatalog::from_toml(
        include_str!("../../buildings.toml"),
        ResourceCatalog::standard(),
    )
    .unwrap()
}

/// One grassland province of three tiles; HOME (1000 people) founds nation 0
/// with 10 000 gold and runs a fully staffed plantation (5000 grain a turn).
fn farming() -> Simulation {
    let map = Map::new(3, 1, vec![Area::new(0.5, 0.45); 3], vec![1; 3]);
    let mut finder = PathFinder::new(3, 1);
    let mut world = World::new(map, vec![Province::new(1)]);
    world.set_building_catalog(catalog());
    world
        .add_settlement_at(
            1,
            Position { x: 0, y: 0 },
            Settlement::new(HOME, 100_000, 1_000, Arc::default()),
        )
        .unwrap();
    world.deposit_nation_gold(NATION, 10_000).unwrap();
    let mut farm = Building::new(
        FARM,
        Position { x: 2, y: 0 },
        catalog().get_blueprint("plantation").unwrap(),
    );
    farm.set_target_load(1.0).unwrap();
    world.add_building(HOME, farm, &mut finder).unwrap();
    Simulation::new(world).unwrap()
}

fn enact(simulation: &mut Simulation, decree: &str) {
    simulation
        .queue_nation_decision(NationDecision::new(
            NATION,
            vec![NationAction::EnactDecree {
                decree: DecreeId::new(decree).unwrap(),
            }],
        ))
        .unwrap();
}

fn grain(report: &SimulationTurnReport) -> u64 {
    let inventory = &report.settlements[&HOME].inventory;
    assert!(inventory.is_balanced());
    inventory
        .produced
        .get(&material("grain"))
        .copied()
        .unwrap_or(0)
}

// ---------------------------------------------------------------- production

#[test]
fn a_production_decree_changes_the_output_of_the_materials_it_names() {
    let mut simulation = farming();
    assert_eq!(grain(&simulation.step().unwrap()), 5_000);
    // Agricultural Decree: +20% tier-1 raw food, from the turn after enacting.
    enact(&mut simulation, "agricultural_decree");
    simulation.step().unwrap();
    assert_eq!(grain(&simulation.step().unwrap()), 6_000);
}

#[test]
fn production_changes_of_several_decrees_add_up() {
    let mut simulation = farming();
    // +20% and −15% (Mobilization lowers everything): 5000 × 1.05.
    enact(&mut simulation, "agricultural_decree");
    simulation.step().unwrap();
    enact(&mut simulation, "mobilization");
    simulation.step().unwrap();
    assert_eq!(grain(&simulation.step().unwrap()), 5_250);
}

#[test]
fn a_settlement_under_attack_produces_half() {
    let mut simulation = farming();
    simulation.set_settlement_under_attack(HOME, true).unwrap();
    assert_eq!(grain(&simulation.step().unwrap()), 2_500);
    // The siege multiplies the decree's output too: 5000 × 1.2 × 0.5.
    simulation.set_settlement_under_attack(HOME, false).unwrap();
    enact(&mut simulation, "agricultural_decree");
    simulation.step().unwrap();
    simulation.set_settlement_under_attack(HOME, true).unwrap();
    let forecast = simulation_core::application::queries::forecast::forecast(
        simulation.world(),
        HOME,
        &[],
        &[],
    )
    .unwrap()
    .economic_forecast;
    let grain_output = grain(&simulation.step().unwrap());
    assert_eq!(grain_output, 3_000);
    let resource = material("grain");
    assert_eq!(forecast.resources[&resource].feasible_output, grain_output);
    assert_eq!(
        forecast.buildings[&FARM].feasible_output[&resource],
        grain_output
    );
}

// ---------------------------------------------------------------- construction

/// Material cost of a building type as the settlement observes it.
fn observed_cost(simulation: &Simulation, building: &str, resource: &str) -> u32 {
    let observation = simulation.observe(HOME).unwrap();
    let building = observation
        .building_types
        .iter()
        .find(|observed| observed.building_type.as_str() == building)
        .unwrap();
    building.construction_resources[&material(resource)]
}

#[test]
fn construction_decrees_lower_the_material_cost_and_walls_cost_less_again() {
    let mut simulation = farming();
    assert_eq!(observed_cost(&simulation, "plantation", "wood"), 2_000);
    assert_eq!(
        observed_cost(&simulation, "wall_1", "fortification_components"),
        4_000
    );
    // Great Construction: −20% for every building.
    enact(&mut simulation, "great_construction");
    simulation.step().unwrap();
    simulation.step().unwrap();
    assert_eq!(observed_cost(&simulation, "plantation", "wood"), 1_600);
    assert_eq!(
        observed_cost(&simulation, "wall_1", "fortification_components"),
        3_200
    );
    // National Fortification: another −30% for walls only.
    enact(&mut simulation, "national_fortification");
    simulation.step().unwrap();
    simulation.step().unwrap();
    assert_eq!(observed_cost(&simulation, "plantation", "wood"), 1_600);
    assert_eq!(
        observed_cost(&simulation, "wall_1", "fortification_components"),
        2_000
    );
    let wall = catalog().get_blueprint("wall_1").unwrap();
    let cost = simulation.world().effective_construction_cost(HOME, &wall);
    assert_eq!(
        cost.needed_resources[&material("fortification_components")],
        2_000
    );
    assert_eq!(
        cost.turn_cost,
        wall.construction_cost().turn_cost,
        "turns stay"
    );
}

// ---------------------------------------------------------------- food rationing

/// HOME (1000 people) needs 10 grain and 10 wood per person and holds
/// `grain` grain and plenty of wood; no buildings.
fn hungry(grain: u32) -> Simulation {
    use simulation_core::settlement::{NeedRegistry, NeedTier};
    let needs = Arc::new(NeedRegistry::new(vec![NeedTier {
        min_population: 0,
        needs_per_capita: [(material("grain"), 10), (material("wood"), 10)]
            .into_iter()
            .collect(),
    }]));
    let map = Map::new(1, 1, vec![Area::new(0.5, 0.45)], vec![1]);
    let mut world = World::new(map, vec![Province::new(1)]);
    let mut settlement = Settlement::new(HOME, 100_000, 1_000, needs);
    settlement.deposit(material("grain"), grain);
    settlement.deposit(material("wood"), 50_000);
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, settlement)
        .unwrap();
    world.deposit_nation_gold(NATION, 10_000).unwrap();
    Simulation::new(world).unwrap()
}

#[test]
fn food_rationing_lowers_the_food_the_people_need_and_eat() {
    let mut simulation = hungry(30_000);
    let needs = |simulation: &Simulation| simulation.observe(HOME).unwrap().needs_per_turn;
    assert_eq!(needs(&simulation)[&material("grain")], 10_000);
    enact(&mut simulation, "food_rationing");
    simulation.step().unwrap();
    // Active from this turn: −25% food; wood is no food and stays.
    assert_eq!(needs(&simulation)[&material("grain")], 7_500);
    assert_eq!(needs(&simulation)[&material("wood")], 10_000);
    let projected = simulation_core::application::queries::forecast::forecast(
        simulation.world(),
        HOME,
        &[],
        &[],
    )
    .unwrap()
    .economic_forecast;
    let report = simulation.step().unwrap();
    let inventory = &report.settlements[&HOME].inventory;
    assert!(inventory.is_balanced());
    assert_eq!(inventory.population_consumed[&material("grain")], 7_500);
    assert_eq!(inventory.population_consumed[&material("wood")], 10_000);
    for resource in [material("grain"), material("wood")] {
        assert_eq!(
            projected.resources[&resource].expected_population_consumption,
            inventory.population_consumed[&resource]
        );
        assert_eq!(projected.resources[&resource].expected_unmet_needs, 0);
    }
}

#[test]
fn satisfaction_is_measured_against_the_rationed_demand() {
    // 7 500 grain: everything the rationed people need.
    let mut simulation = hungry(7_500 + 10_000);
    enact(&mut simulation, "food_rationing");
    simulation.step().unwrap();
    let report = simulation.step().unwrap();
    let consumption = &report.settlements[&HOME].consumption;
    assert_eq!(consumption.satisfaction_percent, 1.0);
    assert!(consumption.missing_resources.is_empty());
}

// ---------------------------------------------------------------- caravans

#[test]
fn free_trade_speeds_up_the_caravans_of_its_nation() {
    let mut simulation = farming();
    assert_eq!(simulation.world().caravan_speed(HOME), 10);
    enact(&mut simulation, "free_trade");
    simulation.step().unwrap();
    // +25%: 12.5 tiles, rounded down.
    assert_eq!(simulation.world().caravan_speed(HOME), 12);
    let mut world = simulation.into_world();
    world.set_caravan_speed(3);
    assert_eq!(world.caravan_speed(HOME), 3, "3.75 rounded down");
    world.set_caravan_speed(0);
    assert_eq!(world.caravan_speed(HOME), 1, "a caravan always moves");
}

#[test]
fn a_caravan_moves_its_speed_every_turn() {
    use simulation_core::settlement::decision::{
        OfferSide, OfferSpec, SettlementAction, SettlementDecision,
    };
    // Two settlements 30 tiles apart on a road of grassland.
    let map = Map::new(31, 1, vec![Area::new(0.5, 0.45); 31], {
        let mut provinces = vec![1; 16];
        provinces.extend(vec![2; 15]);
        provinces
    });
    let mut world = World::new(map, vec![Province::new(1), Province::new(2)]);
    let mut home = Settlement::new(HOME, 100_000, 100, Arc::default());
    home.deposit(material("grain"), 100);
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, home)
        .unwrap();
    world
        .add_settlement_at(
            2,
            Position { x: 30, y: 0 },
            Settlement::new(SettlementId(2), 100_000, 100, Arc::default()),
        )
        .unwrap();
    world.set_caravan_speed(7);
    let mut simulation = Simulation::new(world).unwrap();
    simulation
        .queue_decision(SettlementDecision::new(
            HOME,
            vec![SettlementAction::OrderCaravan {
                receiver_id: SettlementId(2),
                offers: vec![OfferSpec {
                    resource: material("grain"),
                    side: OfferSide::Sell,
                    units: 10,
                    price_per_unit: 1,
                }],
            }],
        ))
        .unwrap();
    simulation.step().unwrap();
    let position = |simulation: &Simulation| simulation.world().caravans()[0].position();
    assert_eq!(position(&simulation).0, 0, "routed at the end of the turn");
    simulation.step().unwrap();
    assert_eq!(position(&simulation).0, 7);
    simulation.step().unwrap();
    assert_eq!(position(&simulation).0, 14);
}

// ---------------------------------------------------------------- military levy

#[test]
fn the_military_levy_taxes_unit_equipment_at_a_multiple_of_the_rate() {
    let mut world = farming().into_world();
    // A ranch beside the plantation: 3750 cattle a turn (75% on grassland).
    let mut ranch = Building::new(
        BuildingId(2),
        Position { x: 1, y: 0 },
        catalog().get_blueprint("ranch").unwrap(),
    );
    ranch.set_target_load(1.0).unwrap();
    world
        .add_building(HOME, ranch, &mut PathFinder::new(3, 1))
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let taxes = |report: &SimulationTurnReport| {
        report.settlements[&HOME]
            .taxation
            .clone()
            .expect("an owned settlement")
    };
    let before = taxes(&simulation.step().unwrap());
    assert_eq!(before.levy_rate, None);
    assert_eq!(before.production_tax[&material("grain")], 500);
    assert_eq!(before.production_tax[&material("cattle")], 375);

    enact(&mut simulation, "military_levy");
    simulation.step().unwrap();
    let projection = simulation_core::application::queries::forecast::forecast(
        simulation.world(),
        HOME,
        &[],
        &[],
    )
    .unwrap()
    .economic_forecast;
    let levied = taxes(&simulation.step().unwrap());
    for name in ["grain", "cattle"] {
        let resource = material(name);
        assert_eq!(
            projection.resources[&resource].expected_production_tax,
            levied.production_tax[&resource]
        );
    }
    assert!((levied.levy_rate.unwrap() - 0.2).abs() < 1e-6);
    assert_eq!(levied.nominal_rate, levied.effective_rate);
    assert_eq!(
        levied.production_tax[&material("grain")],
        500,
        "no equipment"
    );
    assert_eq!(levied.production_tax[&material("cattle")], 750);
}
