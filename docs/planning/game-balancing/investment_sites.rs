//! Emit directed A* costs for opening construction sites without changing the bridge.
use simulation_core::application::scenario::Scenario;
use simulation_core::buildings::productivity::TravelCostSource;
use simulation_core::spatial::TileOccupancy;
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::settlement_environment::AStarTravelCosts;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let scenario_path = args
        .next()
        .ok_or("usage: investment_sites SCENARIO SEED...")?;
    println!("seed,actor,province,capital_x,capital_y,x,y,coastal,biome,cost,elevation");
    for seed in args {
        let seed = seed.parse()?;
        let scenario = Scenario::load_without_opening_decisions(&scenario_path, Some(seed))?;
        let world = scenario.simulation.world();
        let map = world.map();
        let mut finder = PathFinder::new(map.width, map.height);
        let mut travel = AStarTravelCosts::new(map, &mut finder);
        for settlement in world.settlements() {
            let id = settlement.id();
            let capital = settlement.capital().unwrap();
            let province = world.province_at(capital).unwrap();
            for site in world.controlled_positions(id).unwrap() {
                if map.validate_building_position(site).is_err()
                    || world.territory().tile_at(site).occupancy() != TileOccupancy::Empty
                {
                    continue;
                }
                let area = &map.terrain[map.tile_index(site).unwrap()];
                let cost = travel.travel_cost(capital, site);
                println!(
                    "{seed},{},{province},{},{},{},{},{},{:?},{},{}",
                    id.0,
                    capital.x,
                    capital.y,
                    site.x,
                    site.y,
                    map.is_coastal(site),
                    map.biome_at(site).unwrap(),
                    cost.map(|value| value.to_string()).unwrap_or_default(),
                    area.elevation_val,
                );
            }
        }
    }
    Ok(())
}
