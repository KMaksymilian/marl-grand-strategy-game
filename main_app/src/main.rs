use adapters::session::agents::{Agents, PythonAgents};
use adapters::session::demo;
use adapters::session::runner::NationScript;
use adapters::view::map::deposit_palette::DepositPalette;
use adapters::view::map::game_screen::GameScreen;
use macroquad::prelude::*;
use simulation_core::application::scenario::Scenario;
use simulation_core::buildings::catalog::BuildingCatalog;
use simulation_core::configuration::Configuration;
use simulation_core::economy::ResourceCatalog;
use simulation_core::military::UnitCatalog;
use simulation_core::nation::decree_catalog::DecreeCatalog;
use simulation_core::nation::diplomacy::DiplomacyRules;
use simulation_core::settlement::happiness::HappinessRules;
use simulation_core::settlement::{NeedRegistry, start::SettlementStart};
use simulation_core::simulation::Simulation;
use simulation_core::world::generation::world_builder::WorldBuilder;
use simulation_core::world::terrain::elevation::Elevation;
use simulation_core::world::{Position, World};
use std::collections::{BTreeMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::Arc;

/// Nations on the generated map: its settlements are split among them.
const NATIONS: usize = 16;

const USAGE: &str = "use [--scenario FILE.toml | --demo] [--agents CONFIG.toml] [--python EXE]";

/// The command line:
/// - `--scenario FILE.toml`: play a scenario instead of a generated map;
/// - `--demo`: the small scripted world for trying the view
///   (`scenarios/viewer-demo.toml`), whose nations ally, trade and fight;
/// - `--agents CONFIG.toml`: the ML Brains agents of this configuration decide
///   for nations and settlements (`python -m ml_brain.viewer_server`, e.g.
///   `scenarios/experiments/viewer-llm.toml`); `--python EXE` chooses the
///   interpreter. Without agents nobody decides (but the demo's script).
#[derive(Debug, Default, PartialEq)]
struct Arguments {
    scenario: Option<PathBuf>,
    demo: bool,
    agents: Option<PathBuf>,
    python: Option<String>,
}

impl Arguments {
    fn parse(arguments: impl IntoIterator<Item = String>) -> Result<Self, String> {
        let mut parsed = Self::default();
        let mut arguments = arguments.into_iter();
        while let Some(argument) = arguments.next() {
            let mut value = || {
                arguments
                    .next()
                    .ok_or_else(|| format!("{argument} needs a value; {USAGE}"))
            };
            match argument.as_str() {
                "--scenario" => parsed.scenario = Some(value()?.into()),
                "--demo" => parsed.demo = true,
                "--agents" => parsed.agents = Some(value()?.into()),
                "--python" => parsed.python = Some(value()?),
                other => return Err(format!("unknown argument {other}; {USAGE}")),
            }
        }
        if parsed.demo && parsed.scenario.is_some() {
            return Err(format!("--demo and --scenario exclude each other; {USAGE}"));
        }
        Ok(parsed)
    }

    fn agents(&self) -> Option<Box<dyn Agents>> {
        let config = self.agents.as_deref()?;
        let python = self.python.as_deref().unwrap_or("python");
        let agents = PythonAgents::spawn(python, config, Path::new("."))
            .unwrap_or_else(|error| panic!("cannot start {python} for the agents: {error}"));
        info!("Agents: {}", config.display());
        Some(Box::new(agents))
    }
}

/// A scenario with its opening decisions queued for the first turn.
fn scenario_simulation(path: &Path) -> Simulation {
    let scenario = Scenario::load(path).unwrap_or_else(|error| panic!("{error}"));
    let mut simulation = scenario.simulation;
    for decision in scenario.opening_decisions {
        simulation
            .queue_decision(decision)
            .unwrap_or_else(|error| panic!("opening decision: {error:?}"));
    }
    info!("Scenario {}", path.display());
    simulation
}

/// Splits the settlement sites (province, capital) into at most `count`
/// nations of neighbouring provinces. The cores are spread out (each next one
/// the site farthest from those chosen); every core then grows over the
/// province graph, one ring at a time, and sites no core reaches (islands)
/// become nations of their own. The first site of a nation is its capital.
fn group_into_nations(
    world: &World,
    sites: &[(usize, Position)],
    count: usize,
) -> Vec<Vec<(usize, Position)>> {
    if sites.is_empty() || count == 0 {
        return Vec::new();
    }
    let distance = |a: Position, b: Position| {
        let (dx, dy) = (i64::from(a.x - b.x), i64::from(a.y - b.y));
        dx * dx + dy * dy
    };
    let mut cores = vec![0];
    while cores.len() < count.min(sites.len()) {
        let farthest = (0..sites.len())
            .max_by_key(|&site| {
                let nearest = cores
                    .iter()
                    .map(|&core| distance(sites[site].1, sites[core].1))
                    .min();
                (nearest, std::cmp::Reverse(site))
            })
            .expect("sites is not empty");
        cores.push(farthest);
    }
    let index: BTreeMap<usize, usize> = sites
        .iter()
        .enumerate()
        .map(|(site, &(province, _))| (province, site))
        .collect();
    let mut nation_of = vec![None; sites.len()];
    let mut queue = VecDeque::new();
    for (nation, &core) in cores.iter().enumerate() {
        nation_of[core] = Some(nation);
        queue.push_back(core);
    }
    let mut nations: Vec<Vec<usize>> = cores.iter().map(|&core| vec![core]).collect();
    while let Some(site) = queue.pop_front() {
        let nation = nation_of[site].expect("queued sites have a nation");
        for neighbour in world.province_graph().neighbors(sites[site].0) {
            if let Some(&other) = index.get(&neighbour)
                && nation_of[other].is_none()
            {
                nation_of[other] = Some(nation);
                nations[nation].push(other);
                queue.push_back(other);
            }
        }
    }
    for (site, nation) in nation_of.iter().enumerate() {
        if nation.is_none() {
            nations.push(vec![site]);
        }
    }
    nations
        .into_iter()
        .map(|members| members.into_iter().map(|site| sites[site]).collect())
        .collect()
}

/// The land tile nearest to the centre of a province, for its capital; None
/// for a province of open sea. (Without a site of its own the world takes the
/// first land tile in reading order, at the province's northern edge.)
fn capital_near_centre(world: &World, province_id: usize) -> Option<Position> {
    let province = world.province(province_id).ok()?;
    let centre = province.centroid();
    province
        .territory()
        .iter()
        .filter(|&&point| {
            world
                .map()
                .terrain_at(point)
                .is_some_and(|area| area.determine_elevation() != Elevation::Ocean)
        })
        .min_by_key(|point| {
            let dx = point.0.abs_diff(centre.0);
            let dy = point.1.abs_diff(centre.1);
            (dx * dx + dy * dy, point.1, point.0)
        })
        .map(|point| Position {
            x: point.0 as i32,
            y: point.1 as i32,
        })
}

#[macroquad::main("Grand Strategy v1.0")]
async fn main() {
    let arguments =
        Arguments::parse(std::env::args().skip(1)).unwrap_or_else(|error| panic!("{error}"));
    let deposit_palette = DepositPalette::load("deposit_colors.toml")
        .unwrap_or_else(|error| panic!("deposit_colors.toml: {error}"));
    let (simulation, script): (Simulation, Option<Box<dyn NationScript>>) = if arguments.demo {
        let (simulation, script) =
            demo::load(Path::new(demo::DEMO_SCENARIO)).unwrap_or_else(|error| panic!("{error}"));
        info!("Demo scenario {}", demo::DEMO_SCENARIO);
        (simulation, Some(Box::new(script)))
    } else if let Some(path) = &arguments.scenario {
        (scenario_simulation(path), None)
    } else {
        (generated_simulation(), None)
    };
    let mut game_screen = GameScreen::new(simulation, arguments.agents(), script, &deposit_palette);

    loop {
        clear_background(LIGHTGRAY);
        game_screen.run();
        next_frame().await
    }
}

/// The default map: a generated world settled by `NATIONS` nations.
fn generated_simulation() -> Simulation {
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
    // Every province with land gets a settlement near its centre; they are
    // split among nations of neighbouring provinces.
    let sites: Vec<(usize, Position)> = world
        .provinces()
        .iter()
        .filter_map(|province| Some((province.id(), capital_near_centre(&world, province.id())?)))
        .collect();
    let nations = group_into_nations(&world, &sites, NATIONS);
    let mut founded = 0;
    for members in &nations {
        let mut nation = None;
        for &(province, capital) in members {
            let id = match nation {
                None => world.found_settlement(province, Some(capital), &start),
                Some(nation) => {
                    world.found_settlement_in_nation(nation, province, Some(capital), &start)
                }
            };
            if let Ok(id) = id {
                nation = nation.or_else(|| world.settlement_owner(id));
                founded += 1;
            }
        }
    }
    info!(
        "Founded {} settlements in {} nations",
        founded,
        nations.len()
    );
    world
        .set_unit_catalog(Arc::new(units))
        .unwrap_or_else(|error| panic!("units.toml: {error:?}"));
    world
        .set_decree_catalog(Arc::new(decrees))
        .expect("a new world has no decrees yet");
    world
        .set_diplomacy_rules(Arc::new(diplomacy))
        .expect("a new world has no diplomacy yet");
    Simulation::new(world).expect("a generated world is a valid map")
}

#[cfg(test)]
mod tests {
    use super::*;
    use simulation_core::world::terrain::area::Area;
    use simulation_core::world::{Map, Province};

    #[test]
    fn the_capital_is_the_land_tile_nearest_to_the_centre_of_the_province() {
        // Province 1 is the 5×3 block; sea covers its centre (2, 1).
        let (land, sea) = (Area::new(0.6, 0.5), Area::new(0.0, 0.5));
        let mut terrain = vec![land; 15];
        terrain[7] = sea;
        let mut province = Province::new(1);
        province.territory = (0..3)
            .flat_map(|y| (0..5).map(move |x| simulation_core::world::Point(x, y)))
            .collect();
        let world = World::new(Map::new(5, 3, terrain, vec![1; 15]), vec![province]);
        // Four neighbours are equally near: the northern one, then the western.
        assert_eq!(
            capital_near_centre(&world, 1),
            Some(Position { x: 2, y: 0 })
        );

        let mut ocean = Province::new(2);
        ocean.territory = vec![simulation_core::world::Point(0, 0)];
        let world = World::new(Map::new(1, 1, vec![sea], vec![2]), vec![ocean]);
        assert_eq!(capital_near_centre(&world, 2), None);
        assert_eq!(capital_near_centre(&world, 9), None);
    }

    fn arguments(line: &str) -> Result<Arguments, String> {
        Arguments::parse(line.split_whitespace().map(str::to_owned))
    }

    #[test]
    fn the_command_line_chooses_the_world() {
        assert_eq!(arguments(""), Ok(Arguments::default()));
        assert_eq!(
            arguments("--scenario scenarios/a.toml --agents llm.toml --python py"),
            Ok(Arguments {
                scenario: Some("scenarios/a.toml".into()),
                demo: false,
                agents: Some("llm.toml".into()),
                python: Some("py".to_owned()),
            })
        );
        assert!(arguments("--demo").unwrap().demo);
        assert!(arguments("--demo --scenario a.toml").is_err());
        assert!(arguments("--scenario").is_err());
        assert!(arguments("--fast").is_err());
        assert!(arguments("--agents").is_err());
    }

    #[test]
    fn settlements_are_split_into_nations_of_neighbouring_provinces() {
        // Provinces 0–5 in a row, one tile each; province 6 is an island
        // behind the sea tile 6.
        let (land, sea) = (Area::new(0.6, 0.5), Area::new(0.0, 0.5));
        let mut terrain = vec![land; 8];
        terrain[6] = sea;
        let territory = vec![0, 1, 2, 3, 4, 5, 9, 6];
        let provinces = [0, 1, 2, 3, 4, 5, 6, 9]
            .into_iter()
            .map(Province::new)
            .collect();
        let world = World::new(Map::new(8, 1, terrain, territory), provinces);
        let site = |province: usize, x: i32| (province, Position { x, y: 0 });
        let sites: Vec<_> = [0, 1, 2, 3, 4, 5]
            .into_iter()
            .map(|province| site(province, province as i32))
            .chain([site(6, 7)])
            .collect();
        // Cores: the first site, the island (farthest from it), then the
        // middle of the row (province 3); 0 and 3 share the row between them.
        let provinces = |nations: Vec<Vec<(usize, Position)>>| -> Vec<Vec<usize>> {
            nations
                .iter()
                .map(|members| members.iter().map(|&(province, _)| province).collect())
                .collect()
        };
        assert_eq!(
            provinces(group_into_nations(&world, &sites, 3)),
            vec![vec![0, 1], vec![6], vec![3, 2, 4, 5]]
        );
        // With one core the island, which no route reaches, is a nation alone.
        assert_eq!(
            provinces(group_into_nations(&world, &sites, 1)),
            vec![vec![0, 1, 2, 3, 4, 5], vec![6]]
        );
        let first = &group_into_nations(&world, &sites, 3)[2][0];
        assert_eq!(*first, site(3, 3), "the core is the capital");
        assert!(group_into_nations(&world, &[], 3).is_empty());
    }
}
