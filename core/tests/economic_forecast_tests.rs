//! Paired projection versus an actual Rust turn. No reward proxy.
mod common;
use common::material;
use simulation_core::application::queries::forecast::{EconomicForecast, forecast};
use simulation_core::buildings::{
    Building,
    catalog::BuildingCatalog,
    productivity::{
        BuildingProductivityCalculator, ProductionModifier, TravelCostEfficiencyPolicy,
    },
};
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::{BuildingId, BuildingTypeId, SettlementId};
use simulation_core::nation::decree::DecreeId;
use simulation_core::settlement::{
    NeedRegistry, NeedTier, Settlement,
    decision::{OfferSide, OfferSpec},
};
use simulation_core::simulation::{
    NationAction, NationDecision, SettlementAction as Action, SettlementDecision, Simulation,
};
use simulation_core::world::{
    Map, Position, Province, World, pathfinding::path_finder::PathFinder,
    settlement_environment::AStarTravelCosts, terrain::area::Area,
};
use std::collections::HashMap;
use std::sync::Arc;
const ME: SettlementId = SettlementId(1);
const OTHER: SettlementId = SettlementId(2);
const BLUEPRINT: &str = r#"
[[buildings]]
id="mill"
name="Mill"
tier=1
build_turns=2
max_workers=4
cost={grain=4}
behaviors=[{type="production",recipes=[
    {id="bread",inputs={grain=4},outputs={bread=31,stone=17}},
    {id="stone",inputs={grain=4},outputs={bread=17,stone=31}}
]}]
"#;
fn pos(x: i32) -> Position {
    Position { x, y: 0 }
}

fn scenario(grain: u32, capacity: u32, secret: u32) -> Simulation {
    let map = Map::new(5, 1, vec![Area::new(0.5, 0.5); 5], vec![1, 1, 1, 1, 2]);
    let mut finder = PathFinder::new(5, 1);
    let mut actor = Settlement::new(
        ME,
        capacity,
        8,
        Arc::new(NeedRegistry::new(vec![NeedTier {
            min_population: 1,
            needs_per_capita: HashMap::from([(material("bread"), 1)]),
        }])),
    );
    actor.deposit(material("grain"), grain);
    actor.deposit(material("bread"), 3);
    actor.deposit_gold(200);
    actor.set_building_productivity_calculator(
        Some(BuildingProductivityCalculator::new(
            pos(0),
            TravelCostEfficiencyPolicy::new(0, 100).unwrap(),
        )),
        &mut AStarTravelCosts::new(&map, &mut finder),
    );
    actor.add_production_modifier_strategy(ProductionModifier::multiplicative("production", 12500));
    let mut world = World::new(map, vec![Province::new(1), Province::new(2)]);
    world.set_building_catalog(
        BuildingCatalog::from_toml(BLUEPRINT, ResourceCatalog::standard()).unwrap(),
    );
    world.add_settlement_at(1, pos(0), actor).unwrap();
    let mut foreign = Settlement::new(OTHER, 100, 5, Arc::default());
    foreign.deposit_gold(secret);
    world.add_settlement_at(2, pos(4), foreign).unwrap();
    for x in 0..3 {
        let mut b = Building::new(
            BuildingId(x),
            pos(x as i32),
            world.building_catalog().get_blueprint("mill").unwrap(),
        );
        if x == 2 {
            b.select_recipe("stone");
            b.set_target_load(1.).unwrap();
            b.set_active(false);
        }
        world.add_building(ME, b, &mut finder).unwrap();
    }
    Simulation::new(world).unwrap()
}

fn workers(id: u32, n: u32) -> Action {
    Action::SetBuildingWorkers {
        building_id: BuildingId(id),
        workers: n,
    }
}
fn recipe(id: u32, name: &str) -> Action {
    Action::SetBuildingRecipe {
        building_id: BuildingId(id),
        recipe_id: name.into(),
    }
}
fn priority(sim: &Simulation, name: &str) -> Action {
    let mut order = sim.observe(ME).unwrap().inventory.storage_order;
    order.sort_by_key(|r| r != &material(name));
    Action::SetStorageOrder { order }
}

fn compare(mut sim: Simulation, actions: Vec<Action>) -> EconomicForecast {
    let before = sim.observe(ME).unwrap();
    let result = forecast(sim.world(), ME, &actions, &[]).unwrap();
    assert_eq!(before, sim.observe(ME).unwrap());
    assert_eq!(
        result.economic_forecast,
        forecast(sim.world(), ME, &actions, &[])
            .unwrap()
            .economic_forecast
    );
    sim.queue_decision(SettlementDecision::new(ME, actions))
        .unwrap();
    let turn = sim.step().unwrap();
    let rejected: Vec<_> = turn.decisions[0]
        .results
        .iter()
        .filter(|r| !r.is_applied())
        .map(|r| r.index)
        .collect();
    assert_eq!(result.rejected, rejected);
    let inventory = &turn.settlements[&ME].inventory;
    assert!(inventory.is_balanced());
    let f = result.economic_forecast;
    for (r, entry) in &f.resources {
        let get = |m: &simulation_core::settlement::turn_report::MaterialTotals| {
            m.get(r).copied().unwrap_or_default()
        };
        assert_eq!(entry.feasible_output, get(&inventory.produced));
        assert_eq!(entry.expected_production_tax, get(&inventory.taxed));
        assert_eq!(
            entry.expected_population_consumption,
            get(&inventory.population_consumed)
        );
        assert_eq!(
            entry.expected_production_consumption,
            get(&inventory.production_consumed)
        );
        assert_eq!(
            entry.expected_project_consumption,
            get(&inventory.project_consumed)
        );
        assert_eq!(entry.expected_end_stock, get(&inventory.closing_stock));
        assert_eq!(
            entry.expected_loss,
            inventory
                .losses
                .iter()
                .filter(|l| &l.resource == r)
                .map(|l| l.amount)
                .sum::<u64>()
        );
        assert_eq!(
            entry.feasible_output,
            f.buildings
                .values()
                .map(|b| get(&b.feasible_output))
                .sum::<u64>()
        );
    }
    f
}

#[test]
fn production_and_storage_match_execution_across_regimes() {
    for grain in [0, 2, 4, 8] {
        for staff in [0, 2, 4] {
            for capacity in [12, 200] {
                for first in ["bread", "stone"] {
                    let sim = scenario(grain, capacity, 10);
                    let actions = vec![
                        workers(0, staff),
                        workers(1, staff),
                        recipe(1, "stone"),
                        recipe(0, "bread"),
                        priority(&sim, first),
                    ];
                    let f = compare(sim, actions);
                    assert_eq!(f.resources[&material("bread")].expected_unmet_needs, 5);
                    assert!(!f.buildings[&BuildingId(2)].active);
                    assert!(f.buildings[&BuildingId(2)].feasible_output.is_empty());
                    if staff == 4 && grain == 8 {
                        assert!(f.resources[&material("bread")].expected_production_tax > 0);
                        assert_ne!(
                            f.buildings[&BuildingId(0)].location_productivity,
                            f.buildings[&BuildingId(1)].location_productivity
                        );
                        if capacity == 12 {
                            assert!(f.summary.expected_loss > 0);
                            assert_eq!(f.resources[&material(first)].expected_accepted_output, 12);
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn isolated_variants_respect_recipe_and_staff_claims() {
    let sim = scenario(4, 20, 1);
    let variants = [
        recipe(0, "bread"),
        recipe(0, "stone"),
        workers(0, 2),
        recipe(0, "bread"),
        recipe(0, "unknown"),
    ];
    let projected = forecast(sim.world(), ME, &[workers(0, 4)], &variants).unwrap();
    let bread = material("bread");
    assert_eq!(
        projected.economic_forecast.resources[&bread].feasible_output,
        0
    );
    assert_eq!(projected.variants[0], projected.variants[3]);
    assert!(projected.variants[2].is_none() && projected.variants[4].is_none());
    let chosen = projected.variants[0].as_ref().unwrap();
    assert!(
        chosen.resources[&bread].feasible_output
            > projected.variants[1].as_ref().unwrap().resources[&bread].feasible_output
    );
    assert_eq!(
        chosen,
        &compare(sim, vec![workers(0, 4), recipe(0, "bread"), workers(0, 2)])
    );
    let sim = scenario(4, 20, 99);
    assert_eq!(
        projected.economic_forecast,
        forecast(sim.world(), ME, &[workers(0, 4)], &[])
            .unwrap()
            .economic_forecast
    );
}

#[test]
fn caravan_commitments_and_market_reservations_compete_with_production() {
    let sale = OfferSpec {
        resource: material("grain"),
        side: OfferSide::Sell,
        units: 2,
        price_per_unit: 4,
    };
    let order = Action::OrderCaravan {
        receiver_id: OTHER,
        offers: vec![
            sale.clone(),
            OfferSpec {
                resource: material("wood"),
                side: OfferSide::Buy,
                units: 2,
                price_per_unit: 5,
            },
        ],
    };
    let f = compare(
        scenario(4, 100, 1),
        vec![order.clone(), workers(0, 4), recipe(0, "bread")],
    );
    let grain = material("grain");
    assert_eq!(f.resources[&grain].current_stock, 2);
    assert_eq!(f.resources[&grain].expected_production_consumption, 2);
    assert_eq!(f.summary.gold, 190);
    let f = compare(
        scenario(4, 100, 1),
        vec![
            order,
            Action::PublishMarketOffers { offers: vec![sale] },
            workers(0, 4),
            recipe(0, "stone"),
        ],
    );
    assert_eq!(f.resources[&grain].available_stock, 0);
    assert_eq!(f.resources[&grain].expected_production_consumption, 0);
    assert_eq!(f.resources[&grain].expected_end_stock, 2);
}

#[test]
fn forecast_prices_construction_and_upgrades_with_the_active_decree() {
    let blueprint = BLUEPRINT
        .replace("id=\"mill\"", "id=\"large_mill\"")
        .replace("build_turns=2", "build_turns=1")
        .replace("grain=4}", "grain=100}");
    for action in [
        Action::Construct {
            building_type: BuildingTypeId::new("large_mill"),
            position: pos(3),
        },
        Action::Upgrade {
            building_type: BuildingTypeId::new("large_mill"),
            building_id: BuildingId(0),
        },
    ] {
        let mut world = scenario(100, 200, 1).into_world();
        world.set_building_catalog(
            BuildingCatalog::from_toml(
                &format!("{BLUEPRINT}{blueprint}"),
                ResourceCatalog::standard(),
            )
            .unwrap(),
        );
        let nation = world.settlement_owner(ME).unwrap();
        world.deposit_nation_gold(nation, 10_000).unwrap();
        let mut sim = Simulation::new(world).unwrap();
        sim.queue_nation_decision(NationDecision::new(
            nation,
            vec![NationAction::EnactDecree {
                decree: DecreeId::new("great_construction").unwrap(),
            }],
        ))
        .unwrap();
        sim.step().unwrap();
        sim.step().unwrap();
        let projected = compare(sim, vec![action]);
        assert_eq!(
            projected.resources[&material("grain")].expected_project_consumption,
            80
        );
    }
}

#[test]
fn construction_spends_allocations_once_and_cancellation_releases_the_tile() {
    let build = Action::Construct {
        building_type: BuildingTypeId::new("mill"),
        position: pos(3),
    };
    let sim = scenario(4, 100, 1);
    let project_id = sim.observe(ME).unwrap().next_project_id.unwrap();
    let f = compare(
        sim,
        vec![
            build.clone(),
            build.clone(),
            Action::CancelProject { project_id },
            build,
        ],
    );
    assert_eq!(f.buildings.len(), 3);
    let grain = &f.resources[&material("grain")];
    assert!(grain.expected_project_consumption > 0);
    assert_eq!(
        grain.expected_end_stock + grain.expected_project_consumption,
        4
    );
    assert_eq!(f.resources[&material("bread")].feasible_output, 0);
}

#[test]
#[ignore = "local timing sample, not a threshold"]
fn measure_queries() {
    use std::{hint::black_box, time::Instant};
    let sim = scenario(4, 20, 1);
    let prefix = [workers(0, 4), recipe(0, "bread")];
    let variants = [priority(&sim, "bread"), priority(&sim, "stone")];
    for kind in ["observation", "forecast", "plan", "two_variants"] {
        let start = Instant::now();
        for _ in 0..500 {
            match kind {
                "observation" => {
                    black_box(sim.observe(ME).unwrap());
                }
                "forecast" => {
                    black_box(forecast(sim.world(), ME, &[], &[]).unwrap());
                }
                "plan" => {
                    black_box(forecast(sim.world(), ME, &prefix, &[]).unwrap());
                }
                _ => {
                    black_box(forecast(sim.world(), ME, &prefix, &variants).unwrap());
                }
            }
        }
        println!("{kind} {:?} per query", start.elapsed() / 500);
    }
}
