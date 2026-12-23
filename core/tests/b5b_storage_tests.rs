mod common;

use common::material;
use simulation_core::buildings::{
    Building,
    definition::{BuildingBehavior, BuildingDefinition},
};
use simulation_core::ids::{BuildingId, SettlementId};
use simulation_core::settlement::happiness::HappinessRules;
use simulation_core::settlement::projects::ProjectCost;
use simulation_core::settlement::{NeedRegistry, NeedTier, Settlement};
use simulation_core::simulation::{SettlementAction, SettlementDecision, Simulation};
use simulation_core::world::{
    Map, Position, Province, World, pathfinding::path_finder::PathFinder, terrain::area::Area,
};
use std::collections::HashMap;
use std::sync::Arc;

const TOWN: SettlementId = SettlementId(1);
const MILL: BuildingId = BuildingId(1);

#[derive(Debug, PartialEq)]
struct Outcome {
    employed: u64,
    grain_used: u64,
    stored_bread: u32,
    stored_stone: u32,
    lost_bread: u64,
    lost_stone: u64,
    next_need: u32,
    next_consumption: u64,
    next_satisfaction: f32,
    next_happiness: f64,
}

fn trial(capacity: u32, first: &str, workers: u32, grain: u32, stone: u32) -> Outcome {
    let mut world = World::new(
        Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![10, 10]),
        vec![Province::new(10)],
    );
    world
        .set_happiness_rules(
            HappinessRules::from_toml(include_str!("../../settlement_happiness.toml")).unwrap(),
        )
        .unwrap();
    let needs = Arc::new(NeedRegistry::new(vec![NeedTier {
        min_population: 1,
        needs_per_capita: HashMap::from([(material("bread"), 1)]),
    }]));
    let mut town = Settlement::new(TOWN, capacity, 10, needs);
    town.deposit(material("grain"), grain);
    town.deposit(material("stone"), stone);
    let capital = Position { x: 0, y: 0 };
    world.add_settlement_at(10, capital, town).unwrap();
    // A two-output fixture isolates admission order from building scheduling.
    let mill = BuildingDefinition::new(
        "mill",
        "Mill",
        1,
        1,
        vec![BuildingBehavior::production(
            vec![(material("grain"), 1)],
            vec![(material("stone"), 20), (material("bread"), 20)],
        )],
        ProjectCost::default(),
    )
    .unwrap();
    world
        .add_building(
            TOWN,
            Building::new(MILL, capital, Arc::new(mill)),
            &mut PathFinder::new(2, 1),
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let opening = simulation.observe(TOWN).unwrap();
    let mut order = opening.inventory.storage_order.clone();
    order.sort_by_key(|r| r != &material(first));
    simulation
        .queue_decision(SettlementDecision::new(
            TOWN,
            vec![
                SettlementAction::SetStorageOrder {
                    order: order.clone(),
                },
                SettlementAction::SetBuildingWorkers {
                    building_id: MILL,
                    workers,
                },
            ],
        ))
        .unwrap();
    let report = simulation.step().unwrap();
    assert_eq!(report.decisions[0].results.len(), 2);
    assert!(
        report.decisions[0]
            .results
            .iter()
            .all(|result| result.is_applied())
    );
    let after = simulation.observe(TOWN).unwrap();
    assert_eq!(after.inventory.storage_order, order);
    if std::env::var_os("B5B_STORAGE_SNAPSHOTS").is_some() {
        println!(
            "B5B {} {} {} {}",
            capacity,
            first,
            opening.to_json(),
            after.to_json()
        );
    }
    let last = after.last_turn.unwrap();
    let bread = material("bread");
    let rock = material("stone");
    let effective = workers > 0 && grain > 0;
    for resource in [&bread, &rock] {
        assert_eq!(
            last.produced.get(resource).copied().unwrap_or(0),
            if effective { 20 } else { 0 }
        );
        assert_eq!(
            last.production_tax.get(resource).copied().unwrap_or(0),
            if effective { 2 } else { 0 }
        );
    }
    assert!(last.population_consumed.is_empty());
    assert_eq!(last.satisfaction_percent, 0.0);
    assert_eq!(after.happiness, Some(0.0));
    // The opening residents consume before this turn's manufactured goods arrive.
    simulation.step().unwrap();
    let next = simulation.observe(TOWN).unwrap();
    let consumption = next.last_turn.unwrap();
    let outcome = Outcome {
        employed: after.workforce.employed,
        grain_used: last
            .production_consumed
            .get(&material("grain"))
            .copied()
            .unwrap_or(0),
        stored_bread: after.inventory.stored.get(&bread).copied().unwrap_or(0),
        stored_stone: after.inventory.stored.get(&rock).copied().unwrap_or(0),
        lost_bread: last.lost.get(&bread).copied().unwrap_or(0),
        lost_stone: last.lost.get(&rock).copied().unwrap_or(0),
        next_need: after.needs_per_turn[&bread],
        next_consumption: consumption
            .population_consumed
            .get(&bread)
            .copied()
            .unwrap_or(0),
        next_satisfaction: consumption.satisfaction_percent,
        next_happiness: next.happiness.unwrap(),
    };
    println!(
        "capacity={capacity} first={first} workers={workers} grain={grain} stone={stone} {outcome:?}"
    );
    outcome
}

#[test]
fn priority_matters_only_when_deliveries_compete_for_capacity() {
    let both = trial(37, "bread", 1, 1, 0);
    assert_eq!(both, trial(37, "stone", 1, 1, 0));
    assert_eq!((both.stored_bread, both.stored_stone), (18, 18));
    assert_eq!((both.lost_bread, both.lost_stone), (0, 0));
    let food = trial(18, "bread", 1, 1, 0);
    let stone = trial(18, "stone", 1, 1, 0);
    assert_eq!((food.stored_bread, food.stored_stone), (18, 0));
    assert_eq!((food.lost_bread, food.lost_stone), (0, 18));
    assert_eq!((stone.stored_bread, stone.stored_stone), (0, 18));
    assert_eq!((stone.lost_bread, stone.lost_stone), (18, 0));
    assert_eq!(food.next_need, stone.next_need);
    assert_eq!(food.next_consumption, u64::from(food.next_need));
    assert_eq!(stone.next_consumption, 0);
    assert_eq!(food.next_satisfaction, 1.0);
    assert_eq!(stone.next_satisfaction, 0.0);
    assert!(food.next_happiness > stone.next_happiness);
}

#[test]
fn staff_inputs_and_free_space_are_separate_constraints() {
    let idle = trial(37, "bread", 0, 1, 0);
    let blocked = trial(37, "bread", 1, 0, 0);
    let full = trial(37, "bread", 1, 1, 36);
    assert_eq!((idle.employed, blocked.employed, full.employed), (0, 1, 1));
    assert_eq!(
        (idle.grain_used, blocked.grain_used, full.grain_used),
        (0, 0, 1)
    );
    assert_eq!(
        (idle.stored_bread, blocked.stored_bread, full.stored_bread),
        (0, 0, 1)
    );
    assert_eq!((full.lost_bread, full.lost_stone), (17, 18));
    assert_eq!(full.next_consumption, 1);
    assert_eq!(full.next_satisfaction, 1.0 / full.next_need as f32);
}
