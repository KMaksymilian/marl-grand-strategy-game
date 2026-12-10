//! Compare observation timing to recomputing each commute from directed A*.
use simulation_core::application::queries::observation::SettlementObservation;
use simulation_core::application::scenario::Scenario;
use simulation_core::ids::SettlementId;
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::settlement_environment::AStarTravelCosts;
use std::collections::BTreeMap;
use std::hint::black_box;
use std::time::{Duration, Instant};

const SAMPLES: usize = 51;

fn elapsed(operation: impl FnOnce()) -> Duration {
    let start = Instant::now();
    operation();
    start.elapsed()
}

fn median_microseconds(mut times: Vec<Duration>) -> f64 {
    times.sort_unstable();
    times[times.len() / 2].as_secs_f64() * 1_000_000.0
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let path = args
        .next()
        .ok_or("usage: commute_observation_benchmark SCENARIO SEED...")?;
    println!(
        "seed,sites,cold_observe_us,warm_observe_us,uncached_commutes_us,json_with_bytes,json_without_bytes,json_with_us,json_without_us"
    );
    for seed in args {
        let seed = seed.parse()?;
        let load = || Scenario::load_without_opening_decisions(&path, Some(seed));
        let scenario = load()?;
        let simulation = &scenario.simulation;
        let mut observations = simulation.observe_all();
        let world = simulation.world();
        let map = world.map();
        let sites: Vec<_> = observations
            .iter()
            .flat_map(|(id, observation)| {
                let calculator = world
                    .settlement(*id)
                    .unwrap()
                    .building_productivity_calculator();
                observation.territory.iter().filter_map(move |tile| {
                    Some((calculator?, tile.position, tile.commute_multiplier?))
                })
            })
            .collect();
        let encode = |state: &BTreeMap<SettlementId, SettlementObservation>| -> usize {
            state
                .values()
                .map(|observation| observation.to_json().len())
                .sum()
        };
        let json_with = encode(&observations);
        let mut cold = Vec::new();
        let mut warm = Vec::new();
        let mut uncached = Vec::new();
        let mut write_with = Vec::new();
        let mut write_without = Vec::new();
        for _ in 0..SAMPLES {
            let fresh = load()?;
            cold.push(elapsed(|| {
                black_box(fresh.simulation.observe_all());
            }));
            warm.push(elapsed(|| {
                black_box(simulation.observe_all());
            }));
            uncached.push(elapsed(|| {
                let mut finder = PathFinder::new(map.width, map.height);
                let mut costs = AStarTravelCosts::new(map, &mut finder);
                for &(calculator, position, expected) in &sites {
                    assert_eq!(calculator.productivity_at(position, &mut costs), expected);
                }
            }));
            write_with.push(elapsed(|| {
                black_box(encode(&observations));
            }));
        }
        for observation in observations.values_mut() {
            for tile in &mut observation.territory {
                tile.commute_multiplier = None;
            }
        }
        let json_without = encode(&observations);
        for _ in 0..SAMPLES {
            write_without.push(elapsed(|| {
                black_box(encode(&observations));
            }));
        }
        println!(
            "{seed},{},{:.1},{:.1},{:.1},{json_with},{json_without},{:.1},{:.1}",
            sites.len(),
            median_microseconds(cold),
            median_microseconds(warm),
            median_microseconds(uncached),
            median_microseconds(write_with),
            median_microseconds(write_without),
        );
    }
    Ok(())
}
