//! Run with: cargo run -p simulation_core --example headless -- --scenario scenarios/reference-trade.toml
use simulation_core::application::scenario::Scenario;
use simulation_core::ids::SettlementId;
use std::collections::HashMap;
use std::io::{self, Write};
use std::sync::Arc;

use simulation_core::buildings::{
    Building,
    definition::{BuildingBehavior, BuildingDefinition},
};
use simulation_core::ids::BuildingId;
use simulation_core::settlement::{NeedRegistry, NeedTier, Settlement, projects::ProjectCost};
use simulation_core::simulation::Simulation;
use simulation_core::world::{
    Map, Position, Province, World, pathfinding::path_finder::PathFinder, terrain::area::Area,
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let first = args.next();
    let mut scenario = if first.as_deref() == Some("--scenario") {
        let path = args.next().ok_or("--scenario requires a TOML path")?;
        Some(Scenario::load(path)?)
    } else {
        None
    };
    let json_lines = match args.next().as_deref() {
        None => false,
        Some("--jsonl") if args.next().is_none() => true,
        _ => return Err("usage: headless [turns | --scenario PATH] [--jsonl]".into()),
    };
    if let Some(scenario) = &mut scenario {
        for decision in std::mem::take(&mut scenario.opening_decisions) {
            scenario
                .simulation
                .queue_decision(decision)
                .map_err(|error| format!("invalid opening decision: {error:?}"))?;
        }
        run(&mut scenario.simulation, scenario.turn_limit, json_lines)?;
        if !json_lines {
            println!(
                "Completed {} turns with {} settlements (seed {})",
                scenario.simulation.current_turn(),
                scenario.simulation.world().settlements().count(),
                scenario.seed,
            );
        }
        return Ok(());
    }

    let turns = first
        .map(|value| value.parse::<u64>())
        .transpose()?
        .unwrap_or(10);
    let mut world = World::new(
        Map::new(1, 1, vec![Area::new(0.5, 0.5)], vec![0]),
        vec![Province::new(0)],
    );
    let grain = world
        .resource_catalog()
        .resolve("grain")
        .expect("grain in example catalog");
    let needs = Arc::new(NeedRegistry::new(vec![NeedTier {
        min_population: 1,
        needs_per_capita: HashMap::from([(grain.clone(), 1)]),
    }]));
    let mut settlement = Settlement::new(SettlementId(1), 100, 1, needs);
    settlement.deposit(grain.clone(), 1);
    world
        .add_settlement_at(0, Position { x: 0, y: 0 }, settlement)
        .expect("valid example settlement");
    let definition = Arc::new(
        BuildingDefinition::new(
            "farm",
            "Farm",
            1,
            1,
            vec![BuildingBehavior::production(
                vec![],
                vec![(grain.clone(), 2)],
            )],
            ProjectCost::default(),
        )
        .unwrap(),
    );
    let mut building = Building::new(BuildingId(1), Position { x: 0, y: 0 }, definition);
    building.set_target_load(1.0).expect("valid load");
    world
        .add_building(SettlementId(1), building, &mut PathFinder::new(1, 1))
        .expect("valid example placement");
    let mut simulation = Simulation::new(world)?;
    run(&mut simulation, turns, json_lines)?;
    if !json_lines {
        println!(
            "Completed {} turns; settlement 1 grain: {}",
            simulation.current_turn(),
            simulation
                .world()
                .settlement(SettlementId(1))
                .expect("registered settlement")
                .inventory()
                .amount(grain)
        );
    }
    Ok(())
}

fn run(
    simulation: &mut Simulation,
    turns: u64,
    json_lines: bool,
) -> Result<(), Box<dyn std::error::Error>> {
    if json_lines {
        let mut output = io::stdout().lock();
        for _ in 0..turns {
            let report = simulation.step()?;
            serde_json::to_writer(&mut output, &report)?;
            writeln!(output)?;
        }
        return Ok(());
    }
    for _ in 0..turns {
        simulation.step()?;
    }
    Ok(())
}
