use adapters::view::map::deposit_palette::DepositPalette;
use adapters::view::map::game_screen::GameScreen;
use adapters::view::map::view_generator::ViewGenerator;
use macroquad::prelude::*;
use simulation_core::buildings::catalog::BuildingCatalog;
use simulation_core::configuration::Configuration;
use simulation_core::economy::ResourceCatalog;
use simulation_core::military::UnitCatalog;
use simulation_core::nation::decree_catalog::DecreeCatalog;
use simulation_core::nation::diplomacy::DiplomacyRules;
use simulation_core::settlement::happiness::HappinessRules;
use simulation_core::settlement::{NeedRegistry, start::SettlementStart};
use simulation_core::world::generation::world_builder::WorldBuilder;
use simulation_core::world::pathfinding::path_finder::PathFinder;
use simulation_core::world::{Point, World, terrain::biome::Biome};
use std::sync::Arc;

#[macroquad::main("Grand Strategy v1.0")]
async fn main() {
    let configuration = Configuration::load("configuration.toml")
        .unwrap_or_else(|error| panic!("configuration.toml: {error}"));
    let resources = ResourceCatalog::load("resources.toml")
        .unwrap_or_else(|error| panic!("resources.toml: {error}"));
    info!("Loaded {} materials", resources.materials().len());
    let needs = Arc::new(
        NeedRegistry::load("settlement_needs.toml", &resources)
            .unwrap_or_else(|error| panic!("settlement_needs.toml: {error}")),
    );
    let start = SettlementStart::load("settlement_start.toml", &resources, needs)
        .unwrap_or_else(|error| panic!("settlement_start.toml: {error}"));
    let buildings = BuildingCatalog::load("buildings.toml", &resources)
        .unwrap_or_else(|error| panic!("buildings.toml: {error}"));
    info!("Loaded {} building types", buildings.ids().len());
    let units = UnitCatalog::load("units.toml", &resources)
        .unwrap_or_else(|error| panic!("units.toml: {error}"));
    info!("Loaded {} unit types", units.definitions().len());
    let decrees =
        DecreeCatalog::load("decrees.toml").unwrap_or_else(|error| panic!("decrees.toml: {error}"));
    info!("Loaded {} decrees", decrees.definitions().len());
    let diplomacy = DiplomacyRules::load("diplomacy.toml")
        .unwrap_or_else(|error| panic!("diplomacy.toml: {error}"));
    info!("Truces last {} turns", diplomacy.truce_turns);
    info!(
        "Building productivity uses A* costs: full up to {}, zero from {}",
        configuration
            .economy
            .building_productivity
            .full_productivity_cost(),
        configuration
            .economy
            .building_productivity
            .zero_productivity_cost()
    );
    let mut world: World = WorldBuilder::generate_default_with_resources(Arc::new(resources));
    world
        .set_happiness_rules(
            HappinessRules::load("settlement_happiness.toml")
                .unwrap_or_else(|error| panic!("settlement_happiness.toml: {error}")),
        )
        .expect("a new world has no happiness rules or active timers");
    world.set_building_catalog(buildings);
    world.set_base_trade_limits(configuration.economy.trade_limits);
    if let Some(capacity) = configuration.economy.national_stock_capacity_per_settlement {
        world.set_national_stock_capacity_per_settlement(capacity);
    }
    let map = world.map();
    let (width, height) = map.dimensions();
    let initial_province = (0..height)
        .flat_map(|y| (0..width).map(move |x| Point(x, y)))
        .find_map(|point| {
            let area = map.terrain_at(point)?;
            let province = map.province_id_at(point)?;
            (area.determine_biome() != Biome::Ocean && world.province(province).is_ok())
                .then_some(province)
        })
        .expect("generated world has a land province");
    let founder = world
        .found_settlement(initial_province, None, &start)
        .expect("generated land province supports a settlement");
    info!("Founded initial settlement {:?}", founder);
    world
        .set_unit_catalog(Arc::new(units))
        .unwrap_or_else(|error| panic!("units.toml: {error:?}"));
    world
        .set_decree_catalog(Arc::new(decrees))
        .expect("a new world has no decrees yet");
    world
        .set_diplomacy_rules(Arc::new(diplomacy))
        .expect("a new world has no diplomacy yet");
    let deposit_palette = DepositPalette::load("deposit_colors.toml")
        .unwrap_or_else(|error| panic!("deposit_colors.toml: {error}"));
    let mut game_screen: GameScreen = ViewGenerator::generate(&world, deposit_palette);
    let mut path_finder: PathFinder = PathFinder::new(width, height);

    loop {
        clear_background(LIGHTGRAY);
        game_screen.run(&world, &mut path_finder);
        next_frame().await
    }
}
