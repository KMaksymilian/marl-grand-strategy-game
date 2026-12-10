//! Validated, renderer-independent startup for repeatable scenarios.
use crate::application::commands::settlement::contract::SettlementDecision;
use crate::application::simulation::Simulation;
use crate::buildings::{Building, catalog::BuildingCatalog};
use crate::configuration::Configuration;
use crate::economy::ResourceCatalog;
use crate::ids::{BuildingId, SettlementId};
use crate::military::UnitCatalog;
use crate::nation::{decree_catalog::DecreeCatalog, diplomacy::DiplomacyRules};
use crate::settlement::{
    NeedRegistry, Settlement,
    happiness::HappinessRules,
    start::{RawStart, SettlementStart},
};
use crate::world::{
    Map, Position, Province, World,
    coordinates::Point,
    generation::{
        config::{
            ElevationTuningFineConfig, NoiseConfig, SeedConfig, VoronoiConfig, WarpConfig,
            WorldDimensions,
        },
        world_builder::WorldBuilder,
    },
    pathfinding::path_finder::PathFinder,
    terrain::area::Area,
};
use rand::{RngExt, SeedableRng, rngs::StdRng};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

pub struct Scenario {
    pub simulation: Simulation,
    pub seed: u64,
    pub turn_limit: u64,
    /// Optional scripted inputs for standalone runs. An agent runner can supply its own.
    pub opening_decisions: Vec<SettlementDecision>,
}

#[derive(Debug)]
pub struct ScenarioError(String);

impl std::fmt::Display for ScenarioError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        self.0.fmt(formatter)
    }
}

impl std::error::Error for ScenarioError {}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ScenarioConfig {
    seed: u64,
    turn_limit: u64,
    rules_directory: PathBuf,
    map: MapConfig,
    settlements: Vec<SettlementConfig>,
    #[serde(default)]
    opening_decisions: Vec<SettlementDecision>,
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum MapConfig {
    Authored {
        province_rows: Vec<Vec<usize>>,
        elevation: f32,
        moisture: f32,
    },
    Generated {
        width: usize,
        height: usize,
        province_count: usize,
    },
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SettlementConfig {
    province: usize,
    capital: Option<Position>,
    #[serde(default)]
    gold: u32,
    nation_starting_gold: Option<u32>,
    join_nation_of_settlement: Option<SettlementId>,
    start: RawStart,
    #[serde(default)]
    buildings: Vec<BuildingConfig>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct BuildingConfig {
    id: BuildingId,
    blueprint: String,
    position: Position,
    #[serde(default)]
    workers: u32,
    recipe: Option<String>,
}

impl Scenario {
    pub fn load(path: impl AsRef<Path>) -> Result<Self, ScenarioError> {
        Self::load_with_seed(path, None)
    }

    /// Builds a fresh scenario using the given seed, or the configured seed when omitted.
    pub fn load_with_seed(
        path: impl AsRef<Path>,
        seed: Option<u64>,
    ) -> Result<Self, ScenarioError> {
        Self::load_configured(path.as_ref(), seed, true)
    }

    /// Loads the initial world for a runner that supplies every decision.
    pub fn load_without_opening_decisions(
        path: impl AsRef<Path>,
        seed: Option<u64>,
    ) -> Result<Self, ScenarioError> {
        Self::load_configured(path.as_ref(), seed, false)
    }

    fn load_configured(
        path: &Path,
        seed: Option<u64>,
        include_opening_decisions: bool,
    ) -> Result<Self, ScenarioError> {
        let load = || {
            let source = std::fs::read_to_string(path)
                .map_err(|error| ScenarioError(format!("cannot read scenario: {error}")))?;
            let mut config: ScenarioConfig = toml::from_str(&source)
                .map_err(|error| ScenarioError(format!("invalid scenario TOML: {error}")))?;
            if let Some(seed) = seed {
                config.seed = seed;
            }
            if !include_opening_decisions {
                config.opening_decisions.clear();
            }
            config.build(path.parent().unwrap_or_else(|| Path::new(".")))
        };
        load().map_err(|error| ScenarioError(format!("{}: {error}", path.display())))
    }
}

impl ScenarioConfig {
    fn build(self, base: &Path) -> Result<Scenario, ScenarioError> {
        if self.turn_limit == 0 || self.settlements.len() < 2 {
            return Err(ScenarioError(
                "expected a positive turn_limit and at least two settlements".into(),
            ));
        }
        let rules = base.join(&self.rules_directory);
        let resources = Arc::new(load_rule(&rules, "resources.toml", |path| {
            ResourceCatalog::load(path)
        })?);
        let needs = Arc::new(load_rule(&rules, "settlement_needs.toml", |path| {
            NeedRegistry::load(path, &resources)
        })?);
        let buildings = load_rule(&rules, "buildings.toml", |path| {
            BuildingCatalog::load(path, &resources)
        })?;
        let config = load_rule(&rules, "configuration.toml", |path| {
            Configuration::load(path)
        })?;
        let units = load_rule(&rules, "units.toml", |path| {
            UnitCatalog::load(path, &resources)
        })?;
        let decrees = load_rule(&rules, "decrees.toml", |path| DecreeCatalog::load(path))?;
        let diplomacy = load_rule(&rules, "diplomacy.toml", |path| DiplomacyRules::load(path))?;
        let happiness = load_rule(&rules, "settlement_happiness.toml", |path| {
            HappinessRules::load(path)
        })?;
        let economy = config.economy;

        let authored_map = matches!(self.map, MapConfig::Authored { .. });
        let mut world = self.map.build(self.seed, Arc::clone(&resources))?;
        world.set_building_catalog(buildings);
        world.set_base_trade_limits(economy.trade_limits);
        if let Some(capacity) = economy.national_stock_capacity_per_settlement {
            world.set_national_stock_capacity_per_settlement(capacity);
        }
        world
            .set_unit_catalog(Arc::new(units))
            .map_err(|error| ScenarioError(format!("units.toml: {error:?}")))?;
        world
            .set_decree_catalog(Arc::new(decrees))
            .map_err(|error| ScenarioError(format!("decrees.toml: {error:?}")))?;
        world
            .set_diplomacy_rules(Arc::new(diplomacy))
            .map_err(|error| ScenarioError(format!("diplomacy.toml: {error:?}")))?;
        world
            .set_happiness_rules(happiness)
            .map_err(|error| ScenarioError(format!("settlement_happiness.toml: {error:?}")))?;

        let (width, height) = world.map().dimensions();
        let mut finder = PathFinder::new(width, height);
        for (index, settlement) in self.settlements.into_iter().enumerate() {
            let number = index + 1;
            if authored_map && settlement.capital.is_none() {
                return Err(ScenarioError(format!(
                    "settlement {number}: authored maps require a capital position"
                )));
            }
            let owner = match settlement.join_nation_of_settlement {
                Some(_) if settlement.nation_starting_gold.is_some() => {
                    return Err(ScenarioError(format!(
                        "settlement {number}: nation_starting_gold requires a new nation"
                    )));
                }
                Some(previous) => Some(world.settlement_owner(previous).ok_or_else(|| {
                    ScenarioError(format!(
                        "settlement {number}: cannot join the nation of unknown or later settlement {previous}"
                    ))
                })?),
                None => None,
            };
            let start =
                SettlementStart::from_config(settlement.start, &resources, Arc::clone(&needs))
                    .map_err(|error| ScenarioError(format!("settlement {number}: {error}")))?;
            let id = world
                .found_settlement_with_owner(settlement.province, settlement.capital, &start, owner)
                .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            let capital = world
                .settlement(id)
                .and_then(Settlement::capital)
                .expect("settlement registration assigns a capital");
            if let Some(gold) = settlement.nation_starting_gold {
                let nation = world
                    .settlement_owner(id)
                    .expect("new settlement has an owner");
                world
                    .deposit_nation_gold(nation, gold)
                    .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            }
            world
                .deposit_settlement_gold(id, settlement.gold)
                .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            world
                .configure_building_productivity(
                    id,
                    capital,
                    economy.building_productivity,
                    &mut finder,
                )
                .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            for entry in settlement.buildings {
                let building_id = entry.id;
                let building = entry.build(world.building_catalog()).map_err(|error| {
                    ScenarioError(format!(
                        "settlement {number} building {}: {error}",
                        building_id.0
                    ))
                })?;
                world
                    .add_building(id, building, &mut finder)
                    .map_err(|error| {
                        ScenarioError(format!(
                            "settlement {number} building {}: {error:?}",
                            building_id.0
                        ))
                    })?;
            }
        }
        for decision in &self.opening_decisions {
            if world.settlement(decision.settlement_id).is_none() {
                return Err(ScenarioError(format!(
                    "opening decision for unknown settlement {}",
                    decision.settlement_id
                )));
            }
        }
        let simulation =
            Simulation::new(world).map_err(|error| ScenarioError(error.to_string()))?;
        Ok(Scenario {
            simulation,
            seed: self.seed,
            turn_limit: self.turn_limit,
            opening_decisions: self.opening_decisions,
        })
    }
}

fn load_rule<T, E: std::fmt::Display>(
    directory: &Path,
    name: &str,
    load: impl FnOnce(&Path) -> Result<T, E>,
) -> Result<T, ScenarioError> {
    let path = directory.join(name);
    load(&path).map_err(|error| ScenarioError(format!("{}: {error}", path.display())))
}

impl MapConfig {
    fn build(self, seed: u64, resources: Arc<ResourceCatalog>) -> Result<World, ScenarioError> {
        match self {
            Self::Authored {
                province_rows,
                elevation,
                moisture,
            } => {
                let width = province_rows.first().map_or(0, Vec::len);
                let height = province_rows.len();
                let area = map_area(width, height)?;
                if province_rows.iter().any(|row| row.len() != width)
                    || !(0.0..=1.0).contains(&elevation)
                    || !(0.0..=1.0).contains(&moisture)
                {
                    return Err(ScenarioError(
                        "expected rectangular province rows and terrain values in 0..=1".into(),
                    ));
                }
                let territory: Vec<_> = province_rows.into_iter().flatten().collect();
                let mut provinces = BTreeMap::new();
                for (index, &id) in territory.iter().enumerate() {
                    provinces
                        .entry(id)
                        .or_insert_with(|| Province::new(id))
                        .territory
                        .push(Point(index % width, index / width));
                }
                Ok(World::with_resource_catalog(
                    Map::new(
                        width,
                        height,
                        vec![Area::new(elevation, moisture); area],
                        territory,
                    ),
                    provinces.into_values().collect(),
                    resources,
                ))
            }
            Self::Generated {
                width,
                height,
                province_count,
            } => {
                let area = map_area(width, height)?;
                if !(1..=area).contains(&province_count) {
                    return Err(ScenarioError(
                        "province_count must fit the generated map".into(),
                    ));
                }
                let mut rng = StdRng::seed_from_u64(seed);
                Ok(WorldBuilder::generate_with_resources(
                    WorldDimensions { width, height },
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
                        province_count,
                        ..VoronoiConfig::default()
                    },
                    resources,
                ))
            }
        }
    }
}

fn map_area(width: usize, height: usize) -> Result<usize, ScenarioError> {
    width
        .checked_mul(height)
        .filter(|&area| area > 0 && i32::try_from(width).is_ok() && i32::try_from(height).is_ok())
        .ok_or_else(|| ScenarioError("invalid map dimensions".into()))
}

impl BuildingConfig {
    fn build(self, catalog: &BuildingCatalog) -> Result<Building, ScenarioError> {
        let definition = catalog
            .get_blueprint(&self.blueprint)
            .ok_or_else(|| ScenarioError(format!("unknown blueprint {:?}", self.blueprint)))?;
        let load = Building::load_for_workers(self.workers, definition.max_workers())
            .ok_or_else(|| ScenarioError(format!("invalid staffing target {}", self.workers)))?;
        let mut building = Building::new(self.id, self.position, definition);
        if let Some(recipe) = self.recipe
            && !building.select_recipe(&recipe)
        {
            return Err(ScenarioError(format!("unknown recipe {recipe:?}")));
        }
        building
            .set_target_load(load)
            .map_err(|_| ScenarioError("invalid building load".into()))?;
        Ok(building)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const REFERENCE: &str = include_str!("../../../scenarios/reference-trade.toml");

    #[test]
    fn invalid_configurations_fail_before_the_first_turn() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios");
        for (original, invalid, expected) in [
            ("turn_limit = 500", "turn_limit = 0", "positive turn_limit"),
            ("[0, 0, 0, 1, 1, 1]]", "[0, 0]]", "rectangular"),
            ("x = 5, y = 0", "x = 6, y = 0", "settlement 2"),
            (
                "capital = { x = 5, y = 0 }",
                "",
                "settlement 2: authored maps require a capital position",
            ),
            (
                "wood = 100, grain",
                "unknown = 100, grain",
                "unknown starting material",
            ),
            ("workers = 25", "workers = 26", "invalid staffing target"),
            (
                "settlement_id = 1",
                "settlement_id = 90",
                "unknown settlement 90",
            ),
        ] {
            let source = REFERENCE.replace(original, invalid);
            assert_ne!(source, REFERENCE);
            let config: ScenarioConfig = toml::from_str(&source).unwrap();
            let error = config.build(&base).err().expect("invalid scenario");
            assert!(error.to_string().contains(expected), "{error}");
        }
    }

    #[test]
    fn joining_a_nation_requires_a_previous_settlement_and_no_starting_treasury() {
        let source = include_str!("../../../scenarios/ml-brains-smoke.toml");
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios");
        for (replacement, expected) in [
            (
                "join_nation_of_settlement = 1",
                "unknown or later settlement 1",
            ),
            (
                "join_nation_of_settlement = 99",
                "unknown or later settlement 99",
            ),
            (
                "join_nation_of_settlement = 0\nnation_starting_gold = 1",
                "requires a new nation",
            ),
        ] {
            let text = source.replace("join_nation_of_settlement = 0", replacement);
            let config: ScenarioConfig = toml::from_str(&text).unwrap();
            let error = config.build(&base).err().expect("invalid ownership setup");
            assert!(error.to_string().contains(expected), "{error}");
        }
    }

    #[test]
    fn scenario_loader_can_discard_opening_decisions() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        assert_eq!(Scenario::load(&path).unwrap().opening_decisions.len(), 2);
        assert!(
            Scenario::load_without_opening_decisions(path, None)
                .unwrap()
                .opening_decisions
                .is_empty()
        );
    }

    #[test]
    fn generated_scenarios_choose_capitals_within_the_requested_provinces() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../scenarios/game-balancing/generated.toml");
        for seed in [401, 509] {
            let scenario = Scenario::load_with_seed(&path, Some(seed)).unwrap();
            let world = scenario.simulation.world();
            for (id, province) in [(SettlementId(0), 1), (SettlementId(1), 3)] {
                let capital = world.settlement(id).unwrap().capital().unwrap();
                assert_eq!(world.map().province_at(capital), Some(province));
            }
        }
    }

    #[test]
    fn generated_maps_are_repeatable_for_the_same_seed() {
        let generate = |seed| {
            MapConfig::Generated {
                width: 24,
                height: 24,
                province_count: 6,
            }
            .build(seed, Arc::new(ResourceCatalog::standard().clone()))
            .unwrap()
        };
        let first = generate(123);
        let second = generate(123);
        let third = generate(124);
        let fingerprint = |world: &World| {
            world
                .map()
                .terrain
                .iter()
                .zip(&world.map().territory)
                .map(|(area, &province)| {
                    (
                        area.elevation_val.to_bits(),
                        area.moisture_val.to_bits(),
                        province,
                    )
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(fingerprint(&first), fingerprint(&second));
        assert_ne!(fingerprint(&first), fingerprint(&third));
    }
}
