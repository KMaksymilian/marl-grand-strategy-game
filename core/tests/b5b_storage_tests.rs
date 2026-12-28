mod common;

use common::material;
use serde_json::json;
use simulation_core::buildings::{
    Building,
    catalog::BuildingCatalog,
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

struct StorageScenario {
    capacity: u32,
    population: u32,
    needs: &'static [&'static str],
    grain: u32,
    stone: u32,
    bread_output: u32,
    stone_output: u32,
}

fn storage_simulation(scenario: &StorageScenario) -> Simulation {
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
        needs_per_capita: scenario
            .needs
            .iter()
            .map(|&name| (material(name), 1))
            .collect(),
    }]));
    let mut town = Settlement::new(TOWN, scenario.capacity, scenario.population, needs);
    town.deposit(material("grain"), scenario.grain);
    town.deposit(material("stone"), scenario.stone);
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
            vec![
                (material("stone"), scenario.stone_output),
                (material("bread"), scenario.bread_output),
            ],
        )],
        ProjectCost::default(),
    )
    .unwrap();
    let mut catalog = BuildingCatalog::default();
    catalog.register(mill);
    let mill = catalog.get_blueprint("mill").unwrap();
    world.set_building_catalog(catalog);
    world
        .add_building(
            TOWN,
            Building::new(MILL, capital, mill),
            &mut PathFinder::new(2, 1),
        )
        .unwrap();
    Simulation::new(world).unwrap()
}

fn apply_storage_priority(simulation: &mut Simulation, first: &str, workers: u32) {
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
}

fn trial(capacity: u32, first: &str, workers: u32, grain: u32, stone: u32) -> Outcome {
    let mut simulation = storage_simulation(&StorageScenario {
        capacity,
        population: 10,
        needs: &["bread"],
        grain,
        stone,
        bread_output: 20,
        stone_output: 20,
    });
    let opening = simulation.observe(TOWN).unwrap();
    apply_storage_priority(&mut simulation, first, workers);
    let after = simulation.observe(TOWN).unwrap();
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

#[test]
fn storage_learning_cases() {
    // case, split, better priority, population, capacity, bread output, stone output
    let cases = [
        ("bread_original", "train", "bread", 10, 18, 20, 20),
        ("stone_original", "train", "stone", 10, 18, 20, 20),
        ("bread_small", "train", "bread", 7, 11, 12, 16),
        ("stone_small", "train", "stone", 8, 12, 16, 13),
        ("bread_large", "train", "bread", 13, 23, 24, 29),
        ("stone_large", "train", "stone", 12, 23, 28, 22),
        ("bread_held_out", "validation", "bread", 9, 16, 17, 24),
        ("stone_held_out", "validation", "stone", 11, 20, 25, 16),
        ("bread_partial", "validation", "bread", 12, 21, 21, 18),
        ("stone_partial", "validation", "stone", 13, 22, 18, 23),
        ("ample_space", "control", "bread", 10, 37, 20, 20),
        (
            "recipe_prefers_bread",
            "diagnostic",
            "bread",
            10,
            18,
            10,
            20,
        ),
        (
            "recipe_prefers_stone",
            "diagnostic",
            "stone",
            10,
            18,
            20,
            10,
        ),
        ("mix_a", "mix_train", "bread", 8, 15, 8, 17),
        ("mix_b", "mix_train", "stone", 9, 16, 20, 9),
        ("mix_c", "mix_train", "bread", 12, 21, 12, 26),
        ("mix_d", "mix_train", "stone", 14, 25, 28, 14),
        ("mix_e", "mix_validation", "bread", 11, 20, 11, 23),
        ("mix_f", "mix_validation", "stone", 13, 23, 27, 13),
    ];
    for (name, split, preferred, population, capacity, bread_output, stone_output) in cases {
        let needs: &[_] = match (split, preferred) {
            ("diagnostic" | "mix_train" | "mix_validation", _) => &["bread", "stone"],
            (_, "bread") => &["bread"],
            (_, "stone") => &["stone"],
            _ => unreachable!(),
        };
        let scenario = StorageScenario {
            capacity,
            population,
            needs,
            grain: 1,
            stone: 0,
            bread_output,
            stone_output,
        };
        let mut outcomes = Vec::new();
        for first in ["bread", "stone"] {
            let mut simulation = storage_simulation(&scenario);
            let opening = simulation.observe(TOWN).unwrap();
            // Staffing is an experiment-controlled commitment common to both arms.
            // Keep the historical packet order and opening observation untouched.
            let fixed_plan = simulation_core::application::queries::forecast::forecast(
                simulation.world(),
                TOWN,
                &[SettlementAction::SetBuildingWorkers {
                    building_id: MILL,
                    workers: 1,
                }],
                &[],
            )
            .unwrap();
            apply_storage_priority(&mut simulation, first, 1);
            let after = simulation.observe(TOWN).unwrap();
            let admission = after.last_turn.as_ref().unwrap();
            assert_eq!(admission.satisfaction_percent, 0.0);
            for (resource, amount) in &admission.produced {
                assert_eq!(
                    fixed_plan.economic_forecast.resources[resource].feasible_output,
                    *amount
                );
            }
            for resource in [material("bread"), material("stone")] {
                let accepted = after.inventory.stored.get(&resource).copied().unwrap_or(0);
                let rejected = admission.lost.get(&resource).copied().unwrap_or(0);
                let tax = admission
                    .production_tax
                    .get(&resource)
                    .copied()
                    .unwrap_or(0);
                assert_eq!(
                    u64::from(accepted) + rejected + tax,
                    admission.produced[&resource],
                    "{name} {first} {resource:?}"
                );
            }
            // The one unit of grain has been used. Residents can now consume the admitted stock.
            simulation.step().unwrap();
            let next = simulation.observe(TOWN).unwrap();
            let last = next.last_turn.as_ref().unwrap();
            assert!(last.produced.is_empty());
            outcomes.push((after.inventory.stored.clone(), last.satisfaction_percent));

            if std::env::var_os("B5B_STORAGE_LEARNING_SNAPSHOTS").is_some() {
                let record = json!({
                    "case": name,
                    "split": split,
                    "first": material(first),
                    "opening": opening,
                    "fixed_plan": fixed_plan,
                    "turns": [after, next],
                });
                println!("B5B_LEARNING {record}");
            }
        }
        if split == "control" {
            assert_eq!(outcomes[0], outcomes[1], "{name}");
            assert_eq!(outcomes[0].0[&material("bread")], 18);
            assert_eq!(outcomes[0].0[&material("stone")], 18);
            continue;
        }
        let preferred = usize::from(preferred == "stone");
        let better = outcomes[preferred].1;
        let worse = outcomes[1 - preferred].1;
        if split.starts_with("mix_") {
            assert!(better > worse, "{name} {better} {worse}");
        } else if split == "diagnostic" {
            // Admitting the smaller delivery first leaves room for both materials.
            assert_eq!((better, worse), (0.9, 0.5), "{name}");
        } else {
            assert_eq!(better, 1.0, "{name}");
            assert!(worse < better, "{name}");
        }
    }
}
