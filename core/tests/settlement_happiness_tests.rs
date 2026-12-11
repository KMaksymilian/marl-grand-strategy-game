mod common;

use common::material;
use simulation_core::buildings::Building;
use simulation_core::buildings::definition::{
    BuildingBehavior, BuildingDefinition, ProductionRecipe,
};
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::{BuildingId, NationId, SettlementId};
use simulation_core::nation::decree::DecreeId;
use simulation_core::settlement::happiness::HappinessRules;
use simulation_core::settlement::projects::ProjectCost;
use simulation_core::settlement::{NeedRegistry, NeedTier, Settlement};
use simulation_core::simulation::{NationAction, NationDecision, Simulation};
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::{Map, Position, Province, World, WorldError, terrain::area::Area};
use std::collections::HashMap;
use std::sync::Arc;

const CAPITAL: SettlementId = SettlementId(1);
const NEIGHBOUR: SettlementId = SettlementId(2);
const RIVAL: SettlementId = SettlementId(3);
const HOME_NATION: NationId = NationId(0);
const RIVAL_NATION: NationId = NationId(1);

fn rules() -> HappinessRules {
    HappinessRules::from_toml(include_str!("../../settlement_happiness.toml")).unwrap()
}

fn needs() -> Arc<NeedRegistry> {
    Arc::new(
        NeedRegistry::from_toml(
            include_str!("../../settlement_needs.toml"),
            ResourceCatalog::standard(),
        )
        .unwrap(),
    )
}

fn world(settlement: Settlement) -> World {
    let mut world = World::new(
        Map::new(4, 1, vec![Area::new(0.5, 0.45); 4], vec![10, 10, 20, 30]),
        [10, 20, 30].into_iter().map(Province::new).collect(),
    );
    world.add_settlement(10, settlement).unwrap();
    world.set_happiness_rules(rules()).unwrap();
    world
}

fn score(world: &World, id: SettlementId) -> f64 {
    world.settlement_happiness(id).unwrap().unwrap().score()
}

fn queue_nation_action(simulation: &mut Simulation, action: NationAction) {
    simulation
        .queue_nation_decision(NationDecision::new(HOME_NATION, vec![action]))
        .unwrap();
}

#[test]
fn unmet_needs_lower_happiness_and_income_uses_opening_population() {
    let mut settlement = Settlement::new(CAPITAL, 1_000_000, 1_000, needs());
    for (resource, amount) in settlement.needs_per_turn() {
        settlement.deposit(resource, amount / 4);
    }
    settlement.deposit_gold(u32::MAX);
    let world = world(settlement);
    assert_eq!(score(&world, CAPITAL), 50.0);
    let mut simulation = Simulation::new(world).unwrap();
    let turn = simulation.step().unwrap();
    let settlement = &turn.settlements[&CAPITAL];
    let happiness = settlement.happiness.as_ref().unwrap();

    assert_eq!(settlement.consumption.satisfaction_percent, 0.25);
    assert_eq!(happiness.score, 25.0);
    assert_eq!(happiness.gold_income, 25_000);
    assert_eq!(happiness.gold_tax, 2_500);
    assert_eq!(happiness.gold_credited, 22_500);
    assert_eq!(happiness.demographics.opening_population, 1_000);
    assert_eq!(happiness.demographics.closing_population, 980);
    assert_eq!(simulation.settlement(CAPITAL).unwrap().population(), 980);
    assert_eq!(score(simulation.world(), CAPITAL), 25.0);
    assert_eq!(
        simulation.settlement(CAPITAL).unwrap().gold(),
        u64::from(u32::MAX) + 22_500
    );
    assert_eq!(
        simulation.world().nation(HOME_NATION).unwrap().treasury(),
        2_500
    );
}

#[test]
fn partially_fulfilled_needs_can_grow_population_in_the_same_turn() {
    let mut settlement = Settlement::new(CAPITAL, 100_000, 200, needs());
    for (resource, amount) in settlement.needs_per_turn() {
        settlement.deposit(resource, amount * 3 / 5);
    }
    let mut simulation = Simulation::new(world(settlement)).unwrap();
    queue_nation_action(&mut simulation, NationAction::SetTaxRate { rate: 0.05 });
    let turn = simulation.step().unwrap();
    let report = &turn.settlements[&CAPITAL];
    let happiness = report.happiness.as_ref().unwrap();

    assert_eq!(report.consumption.satisfaction_percent, 0.6);
    assert_eq!(happiness.score, 65.0);
    assert_eq!(happiness.demographics.grew, 10);
    assert_eq!(happiness.demographics.closing_population, 210);
    assert_eq!(simulation.settlement(CAPITAL).unwrap().population(), 210);
    assert!(report.inventory.is_balanced());
}

#[test]
fn low_happiness_preserves_yield_for_default_and_selected_recipes() {
    for has_alternative in [false, true] {
        for (fish_stock, expected_score) in [(0, 0.0), (12, 48.0), (25, 100.0)] {
            let needs = Arc::new(NeedRegistry::new(vec![NeedTier {
                min_population: 1,
                needs_per_capita: HashMap::from([(material("fish"), 1)]),
            }]));
            let mut settlement = Settlement::new(CAPITAL, 1_000, 25, needs);
            settlement.deposit(material("wood"), 100);
            settlement.deposit(material("fish"), fish_stock);
            let mut world = world(settlement);
            let mut recipes = vec![ProductionRecipe {
                id: "planks".into(),
                inputs: vec![(material("wood"), 100)],
                outputs: vec![(material("planks"), 100)],
            }];
            if has_alternative {
                recipes.insert(
                    0,
                    ProductionRecipe {
                        id: "coal".into(),
                        inputs: vec![(material("wood"), 100)],
                        outputs: vec![(material("coal"), 50)],
                    },
                );
            }
            let definition = BuildingDefinition::new(
                "workshop",
                "Workshop",
                3,
                25,
                vec![BuildingBehavior::Production { recipes }],
                ProjectCost::default(),
            )
            .unwrap();
            let mut building =
                Building::new(BuildingId(1), Position { x: 1, y: 0 }, Arc::new(definition));
            if has_alternative {
                assert!(building.select_recipe("planks"));
            }
            building.set_target_load(1.0).unwrap();
            world
                .add_building(CAPITAL, building, &mut PathFinder::new(4, 1))
                .unwrap();
            let mut simulation = Simulation::new(world).unwrap();
            let turn = simulation.step().unwrap();
            let report = &turn.settlements[&CAPITAL];
            let happiness = report.happiness.as_ref().unwrap();

            assert_eq!(happiness.score, expected_score);
            assert_eq!(report.inventory.produced[&material("planks")], 100);
            assert_eq!(report.inventory.production_consumed[&material("wood")], 100);
            assert!(report.inventory.is_balanced());
        }
    }
}

#[test]
fn conquest_cools_down_separately_from_the_nations_capital_loss() {
    let mut world = world(Settlement::new(CAPITAL, 100, 1, Arc::default()));
    world
        .add_settlement_to_nation(
            HOME_NATION,
            20,
            Settlement::new(NEIGHBOUR, 100, 1, Arc::default()),
        )
        .unwrap();
    world
        .add_settlement(30, Settlement::new(RIVAL, 100, 1, Arc::default()))
        .unwrap();
    world.transfer_settlement(CAPITAL, RIVAL_NATION).unwrap();
    let changed_rules =
        HappinessRules::from_toml(&include_str!("../../settlement_happiness.toml").replace(
            "conquest_recovery_per_turn = 5",
            "conquest_recovery_per_turn = 10",
        ))
        .unwrap();
    assert_eq!(
        world.set_happiness_rules(changed_rules),
        Err(WorldError::HappinessRulesLocked)
    );
    assert_eq!(score(&world, CAPITAL), 30.0);
    assert_eq!(score(&world, NEIGHBOUR), 40.0);
    assert_eq!(score(&world, RIVAL), 50.0);

    let mut simulation = Simulation::new(world).unwrap();
    for expected in [80.0, 85.0, 90.0, 95.0, 100.0] {
        let turn = simulation.step().unwrap();
        assert_eq!(
            turn.settlements[&CAPITAL].happiness.as_ref().unwrap().score,
            expected
        );
        assert_eq!(
            turn.settlements[&NEIGHBOUR]
                .happiness
                .as_ref()
                .unwrap()
                .score,
            90.0
        );
    }
}

#[test]
fn an_active_decree_adds_happiness_to_the_score_after_the_base_tax() {
    let mut world = world(Settlement::new(CAPITAL, 100, 1, Arc::default()));
    world.deposit_nation_gold(HOME_NATION, 100).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    queue_nation_action(&mut simulation, NationAction::SetTaxRate { rate: 0.15 });
    queue_nation_action(
        &mut simulation,
        NationAction::EnactDecree {
            decree: DecreeId::new("games").unwrap(),
        },
    );

    let enacting_turn = simulation.step().unwrap();
    assert_eq!(
        enacting_turn.settlements[&CAPITAL]
            .happiness
            .as_ref()
            .unwrap()
            .score,
        95.0
    );
    let active_turn = simulation.step().unwrap();
    assert_eq!(
        active_turn.settlements[&CAPITAL]
            .happiness
            .as_ref()
            .unwrap()
            .score,
        100.0
    );
}
