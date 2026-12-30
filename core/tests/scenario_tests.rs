use simulation_core::application::scenario::Scenario;
use simulation_core::ids::SettlementId;
use simulation_core::world::{Map, Point, Position, terrain::elevation::Elevation};
use std::collections::{BTreeSet, HashSet};
use std::path::Path;

const OCEAN_PROVINCE_ID: usize = 20;

#[test]
fn configured_scenario_has_a_repeatable_start_and_settles_a_delivery() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
    let mut scenario = Scenario::load(&path).unwrap();
    let repeated = Scenario::load(path).unwrap();
    assert_eq!(scenario.seed, repeated.seed);
    assert_eq!(scenario.turn_limit, 500);
    assert_eq!(scenario.simulation.current_turn(), 0);
    assert_eq!(
        serde_json::to_value(scenario.simulation.observe_all()).unwrap(),
        serde_json::to_value(repeated.simulation.observe_all()).unwrap(),
    );

    for decision in scenario.opening_decisions {
        scenario.simulation.queue_decision(decision).unwrap();
    }
    let buyer = SettlementId(1);
    let grain = scenario
        .simulation
        .world()
        .resource_catalog()
        .resolve("grain")
        .unwrap();
    let mut received = 0;
    for _ in 0..scenario.turn_limit {
        let report = scenario.simulation.step().unwrap();
        received += report.settlements[&buyer]
            .trade
            .received
            .get(&grain)
            .copied()
            .unwrap_or(0);
    }
    assert_eq!(scenario.simulation.current_turn(), 500);
    // The two settlements found neutral nations: the buyer receives the 10
    // grain less the 20% customs duty (§8.3).
    assert_eq!(received, 8);
}

#[test]
fn configured_settlement_gold_is_deposited_when_the_scenario_loads() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
    let scenario = Scenario::load(path).unwrap();
    let world = scenario.simulation.world();
    assert_eq!(world.settlement(SettlementId(0)).unwrap().gold(), 0);
    assert_eq!(world.settlement(SettlementId(1)).unwrap().gold(), 5000);
}

#[test]
fn continental_training_has_one_landmass_and_twenty_connected_provinces() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/continental-training.toml");
    let scenario = Scenario::load(path).unwrap();
    let world = scenario.simulation.world();
    let map = world.map();
    let (width, height) = map.dimensions();
    assert_eq!((width, height), (38, 38));
    assert_eq!(map.terrain.len(), width * height);
    assert_eq!(map.territory.len(), width * height);

    let land: HashSet<_> = map
        .terrain
        .iter()
        .enumerate()
        .filter(|(_, tile)| tile.determine_elevation() != Elevation::Ocean)
        .map(|(index, _)| (index % width, index / width))
        .collect();
    assert_eq!(land.len(), 880);
    assert_eq!(map.terrain.len() - land.len(), 564);
    assert!(is_edge_connected(&land), "the mainland must be continuous");
    let biomes: BTreeSet<_> = map
        .terrain
        .iter()
        .map(|tile| tile.determine_biome())
        .collect();
    assert_eq!(biomes.len(), 9, "expected every biome");

    assert_eq!(world.provinces().len(), 21);
    let ocean = world.province(OCEAN_PROVINCE_ID).unwrap();
    let ocean_tiles: HashSet<_> = ocean
        .territory()
        .iter()
        .map(|&Point(x, y)| (x, y))
        .collect();
    assert_eq!(ocean.territory().len(), 564);
    assert_eq!(ocean_tiles.len(), ocean.territory().len());
    assert!(ocean_tiles.is_disjoint(&land));
    assert!(
        ocean_tiles
            .iter()
            .all(|&(x, y)| map.province_id_at(Point(x, y)) == Some(OCEAN_PROVINCE_ID))
    );
    assert_eq!(world.province_owner(OCEAN_PROVINCE_ID).unwrap(), None);
    assert_eq!(world.province_settlement(OCEAN_PROVINCE_ID).unwrap(), None);

    let mut counted_land = 0;
    for province in world
        .provinces()
        .iter()
        .filter(|province| province.id() != OCEAN_PROVINCE_ID)
    {
        let id = province.id();
        let province_land: HashSet<_> = province
            .territory()
            .iter()
            .map(|&Point(x, y)| (x, y))
            .collect();
        assert_eq!(province_land.len(), province.territory().len());
        assert!(
            province_land.is_subset(&land),
            "province {id} includes ocean"
        );
        assert!(
            (40..=50).contains(&province_land.len()),
            "province {id} has {} land tiles",
            province_land.len()
        );
        assert!(is_edge_connected(&province_land), "province {id} is split");
        assert!(
            province_land
                .iter()
                .all(|&(x, y)| map.province_id_at(Point(x, y)) == Some(id))
        );
        counted_land += province_land.len();
    }
    assert_eq!(counted_land, land.len());

    // An inland 2×2 square split 3+1 across provinces rules out a rectangular grid.
    let turns_inside_square = |x, y| {
        let square = [(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)];
        if !square.iter().all(|tile| land.contains(tile)) {
            return false;
        }
        let ids = square.map(|(x, y)| map.province_id_at(Point(x, y)).unwrap());
        ids.iter()
            .any(|id| ids.iter().filter(|other| *other == id).count() == 3)
    };
    assert!((0..height - 1).any(|y| (0..width - 1).any(|x| turns_inside_square(x, y))));
}

fn is_edge_connected(tiles: &HashSet<(usize, usize)>) -> bool {
    let Some(&start) = tiles.iter().next() else {
        return false;
    };
    let mut visited = HashSet::from([start]);
    let mut frontier = vec![start];
    while let Some((x, y)) = frontier.pop() {
        for (dx, dy) in [(-1, 0), (1, 0), (0, -1), (0, 1)] {
            let Some(next) = x.checked_add_signed(dx).zip(y.checked_add_signed(dy)) else {
                continue;
            };
            if tiles.contains(&next) && visited.insert(next) {
                frontier.push(next);
            }
        }
    }
    visited.len() == tiles.len()
}

#[test]
fn continental_training_starts_five_connected_nations_with_the_standard_profile() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/continental-training.toml");
    let scenario = Scenario::load(path).unwrap();
    let world = scenario.simulation.world();
    let map = world.map();
    let graph = world.province_graph();

    assert!(scenario.opening_decisions.is_empty());
    assert_eq!(scenario.simulation.current_turn(), 0);
    assert_eq!(world.settlements().count(), 20);
    assert_eq!(world.nations().len(), 5);

    let profile: toml::Value = toml::from_str(include_str!("../../settlement_start.toml")).unwrap();
    let starting_materials = profile["materials"].as_table().unwrap();
    for province in world
        .provinces()
        .iter()
        .filter(|province| province.id() != OCEAN_PROVINCE_ID)
    {
        let id = province.id();
        let settlement = world
            .settlement(world.province_settlement(id).unwrap().unwrap())
            .unwrap();
        assert_eq!(
            world.province_at(settlement.capital().unwrap()).unwrap(),
            id
        );
        assert_eq!(
            i64::from(settlement.population()),
            profile["population"].as_integer().unwrap()
        );
        assert_eq!(
            settlement.gold(),
            u64::try_from(profile["gold"].as_integer().unwrap()).unwrap()
        );
        assert_eq!(settlement.buildings().count(), 0);
        assert_eq!(
            i64::from(settlement.inventory().capacity()),
            profile["warehouse_capacity"].as_integer().unwrap()
        );
        assert_eq!(
            settlement.inventory().resources().len(),
            starting_materials.len()
        );
        for (name, amount) in starting_materials {
            let resource = world.resource_catalog().resolve(name).unwrap();
            assert_eq!(
                i64::from(settlement.inventory().amount(resource)),
                amount.as_integer().unwrap(),
                "province {id}, {name}"
            );
        }
    }

    for nation in world.nations().iter() {
        let owner = nation.id();
        let members = world.nation_settlements(owner).unwrap();
        assert_eq!(members.len(), 4, "nation {owner}");
        assert_eq!(nation.treasury(), 0);
        assert!(nation.stock().resources().is_empty());

        let province_of = |id| {
            world
                .province_at(world.settlement(id).unwrap().capital().unwrap())
                .unwrap()
        };
        let capital_province = province_of(nation.capital());
        let owned_provinces: Vec<_> = members
            .iter()
            .map(|&id| world.province(province_of(id)).unwrap())
            .collect();
        let area: usize = owned_provinces
            .iter()
            .map(|province| province.territory().len())
            .sum();
        assert!(
            (175..=177).contains(&area),
            "nation {owner} has {area} land tiles"
        );
        assert!(
            owned_provinces
                .iter()
                .any(|province| province.territory().iter().any(|&Point(x, y)| {
                    map.is_coastal(Position {
                        x: x as i32,
                        y: y as i32,
                    })
                })),
            "nation {owner} has no coastline"
        );
        for id in members {
            let route = graph.route(capital_province, province_of(id), |province| {
                world.province_owner(province).unwrap() == Some(owner)
            });
            assert!(route.is_some(), "nation {owner}, settlement {id}");
        }
    }
}

#[test]
fn continental_training_keeps_its_generated_map_when_the_episode_seed_changes() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/continental-training.toml");
    let scenario = Scenario::load(&path).unwrap();
    let episode_seed = scenario.seed ^ 1;
    let reset = Scenario::load_without_opening_decisions(&path, Some(episode_seed)).unwrap();
    assert_eq!(reset.seed, episode_seed);

    let first = scenario.simulation.world().map();
    let second = reset.simulation.world().map();
    let terrain = |map: &Map| {
        map.terrain
            .iter()
            .map(|tile| (tile.elevation_val.to_bits(), tile.moisture_val.to_bits()))
            .collect::<Vec<_>>()
    };
    let first_terrain = terrain(first);
    assert!(
        first_terrain
            .iter()
            .any(|tile| tile.0 != first_terrain[0].0)
    );
    assert!(
        first_terrain
            .iter()
            .any(|tile| tile.1 != first_terrain[0].1)
    );
    assert_eq!(first_terrain, terrain(second));
    assert_eq!(first.territory, second.territory);
}
