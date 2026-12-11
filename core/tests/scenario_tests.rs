use simulation_core::application::scenario::Scenario;
use simulation_core::ids::SettlementId;
use simulation_core::world::{Map, terrain::elevation::Elevation};
use std::path::Path;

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
    assert_eq!(received, 10);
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
fn continental_training_starts_five_connected_nations_with_the_standard_profile() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/continental-training.toml");
    let scenario = Scenario::load(path).unwrap();
    let world = scenario.simulation.world();
    let map = world.map();
    let provinces = world.provinces();
    let graph = world.province_graph();

    assert!(scenario.opening_decisions.is_empty());
    assert_eq!(scenario.simulation.current_turn(), 0);
    assert_eq!(map.dimensions(), (30, 32));
    assert_eq!(map.terrain.len(), 960);
    assert_eq!(map.territory.len(), 960);
    assert!(
        map.terrain
            .iter()
            .all(|tile| tile.determine_elevation() != Elevation::Ocean)
    );
    assert_eq!(provinces.len(), 20);
    assert_eq!(world.settlements().count(), 20);
    assert_eq!(world.nations().len(), 5);

    let profile: toml::Value = toml::from_str(include_str!("../../settlement_start.toml")).unwrap();
    let starting_materials = profile["materials"].as_table().unwrap();
    for province in provinces {
        let id = province.id();
        assert_eq!(province.territory().len(), 48, "province {id}");
        assert!(graph.route(provinces[0].id(), id, |_| true).is_some());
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
