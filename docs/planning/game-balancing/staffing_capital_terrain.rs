//! Inspect the generated study map before the scenario tries to found settlements.
//! Keep the generator arguments aligned with Scenario's Generated map branch.

use rand::{RngExt, SeedableRng, rngs::StdRng};
use simulation_core::world::{
    Position,
    coordinates::Point,
    generation::{
        config::{
            ElevationTuningFineConfig, NoiseConfig, SeedConfig, VoronoiConfig, WarpConfig,
            WorldDimensions,
        },
        world_builder::WorldBuilder,
    },
    terrain::elevation::Elevation,
};

fn main() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [start, end] = args.as_slice() else {
        panic!("usage: staffing_capital_terrain FIRST_SEED LAST_SEED");
    };
    let first = start
        .parse()
        .expect("first seed must be an unsigned integer");
    let last = end.parse().expect("last seed must be an unsigned integer");
    assert!(first <= last, "first seed must precede last seed");
    println!("seed,province,tiles,ocean,non_finite,land");
    for seed in first..=last {
        let mut rng = StdRng::seed_from_u64(seed);
        let world = WorldBuilder::generate(
            WorldDimensions {
                width: 28,
                height: 28,
            },
            SeedConfig {
                points_seed_option: Some(seed),
                borders_seed_option: Some(rng.random()),
                elevation_seed_option: Some(rng.random()),
                moisture_seed_option: Some(rng.random()),
            },
            NoiseConfig::default(),
            WarpConfig::default(),
            ElevationTuningFineConfig::default(),
            VoronoiConfig {
                province_count: 6,
                ..VoronoiConfig::default()
            },
        );
        let map = world.map();
        let (width, height) = map.dimensions();
        let mut counts = [[0; 4]; 6];
        for y in 0..height {
            for x in 0..width {
                let position = Position {
                    x: x as i32,
                    y: y as i32,
                };
                let province = map.province_at(position).unwrap();
                let area = map.terrain_at(Point(x, y)).unwrap();
                let [tiles, ocean, non_finite, land] = &mut counts[province];
                *tiles += 1;
                if !area.elevation_val.is_finite() || !area.moisture_val.is_finite() {
                    *non_finite += 1;
                } else if area.determine_elevation() == Elevation::Ocean {
                    *ocean += 1;
                } else {
                    *land += 1;
                }
            }
        }
        for (province, [tiles, ocean, non_finite, land]) in counts.into_iter().enumerate() {
            println!("{seed},{province},{tiles},{ocean},{non_finite},{land}");
        }
    }
}
