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
    NeedRegistry,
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
        world_builder::{GeneratedLayout, WorldBuilder},
    },
    pathfinding::path_finder::PathFinder,
    terrain::area::Area,
};
use rand::{RngExt, SeedableRng, rngs::StdRng};
use serde::Deserialize;
use std::collections::{BTreeMap, HashSet};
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
    settlement_start: Option<PathBuf>,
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
        seed: Option<u64>,
        #[serde(default)]
        generation: GeneratedMapConfig,
    },
}

#[derive(Deserialize)]
#[serde(default, deny_unknown_fields)]
struct GeneratedMapConfig {
    elevation_scale: f64,
    moisture_scale: f64,
    warp_scale: f64,
    warp_intensity: f64,
    elevation_offset: f64,
    coast_dropoff_power: i32,
    coast_dropoff_strength: f64,
    voronoi_iterations: usize,
    tile_coast: bool,
    province_centers: Option<Vec<Position>>,
}

impl Default for GeneratedMapConfig {
    fn default() -> Self {
        let noise = NoiseConfig::default();
        let warp = WarpConfig::default();
        let elevation = ElevationTuningFineConfig::default();
        Self {
            elevation_scale: noise.elevation_scale,
            moisture_scale: noise.moisture_scale,
            warp_scale: warp.warp_scale,
            warp_intensity: warp.warp_intensity,
            elevation_offset: elevation.final_val_addition,
            coast_dropoff_power: elevation.dropoff_powi,
            coast_dropoff_strength: elevation.dropoff_multiplyer,
            voronoi_iterations: VoronoiConfig::default().iteration_count,
            tile_coast: false,
            province_centers: None,
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SettlementConfig {
    province: usize,
    capital: Position,
    /// Legacy placement for starting gold. Overrides the profile when supplied.
    gold: Option<u32>,
    nation_starting_gold: Option<u32>,
    join_nation_of_settlement: Option<SettlementId>,
    start: Option<RawStart>,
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
        let shared_start = self
            .settlement_start
            .as_deref()
            .map(|name| {
                load_rule(&rules, name, |path| {
                    SettlementStart::load(path, &resources, Arc::clone(&needs))
                })
            })
            .transpose()?;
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

        let mut world = self.map.build(self.seed, Arc::clone(&resources))?;
        world.set_building_catalog(buildings);
        world.set_base_trade_limits(economy.trade_limits);
        if let Some(capacity) = economy.national_stock_capacity_per_settlement {
            world.set_national_stock_capacity_per_settlement(capacity);
        }
        if let Some(speed) = economy.caravan_speed {
            world.set_caravan_speed(speed as usize);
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
            let mut start = match settlement.start {
                Some(raw) => SettlementStart::from_config(raw, &resources, Arc::clone(&needs))
                    .map_err(|error| ScenarioError(format!("settlement {number}: {error}")))?,
                None => shared_start.clone().ok_or_else(|| {
                    ScenarioError(format!(
                        "settlement {number}: expected a start table or a scenario settlement_start file"
                    ))
                })?,
            };
            if let Some(gold) = settlement.gold {
                start.gold = gold;
            }
            let id = world
                .found_settlement_with_owner(
                    settlement.province,
                    Some(settlement.capital),
                    &start,
                    owner,
                )
                .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            if let Some(gold) = settlement.nation_starting_gold {
                let nation = world
                    .settlement_owner(id)
                    .expect("new settlement has an owner");
                world
                    .deposit_nation_gold(nation, gold)
                    .map_err(|error| ScenarioError(format!("settlement {number}: {error:?}")))?;
            }
            world
                .configure_building_productivity(
                    id,
                    settlement.capital,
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
    name: impl AsRef<Path>,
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
                seed: map_seed,
                generation,
            } => {
                let area = map_area(width, height)?;
                if !(1..=area).contains(&province_count) {
                    return Err(ScenarioError(
                        "province_count must fit the generated map".into(),
                    ));
                }
                generation.build(
                    WorldDimensions { width, height },
                    map_seed.unwrap_or(seed),
                    province_count,
                    resources,
                )
            }
        }
    }
}

impl GeneratedMapConfig {
    fn build(
        self,
        dimensions: WorldDimensions,
        seed: u64,
        province_count: usize,
        resources: Arc<ResourceCatalog>,
    ) -> Result<World, ScenarioError> {
        let max_dimension = dimensions.width.max(dimensions.height);
        // Keep both squared coordinate deltas within the range of the Voronoi distance.
        let max_warp = (usize::MAX / 2).isqrt().saturating_sub(max_dimension) as f64;
        if !(0.0..=max_warp).contains(&self.warp_intensity) {
            return Err(ScenarioError(
                "generation.warp_intensity exceeds the supported range".into(),
            ));
        }
        // Perlin samples use isize lattice coordinates, including the higher noise octaves.
        let min_scale = (max_dimension as f64 + self.warp_intensity) / (isize::MAX as f64 / 16.0);
        for (field, scale) in [
            ("elevation_scale", self.elevation_scale),
            ("moisture_scale", self.moisture_scale),
            ("warp_scale", self.warp_scale),
        ] {
            if !scale.is_finite() || scale < min_scale {
                return Err(ScenarioError(format!(
                    "generation.{field} is outside the supported noise scale range"
                )));
            }
        }
        if !self.elevation_offset.is_finite()
            || !self.coast_dropoff_strength.is_finite()
            || self.coast_dropoff_strength < 0.0
            || self.coast_dropoff_power <= 0
            || self.voronoi_iterations == 0
        {
            return Err(ScenarioError(
                "invalid elevation, coast dropoff or Voronoi generation settings".into(),
            ));
        }
        let province_centers = self
            .province_centers
            .map(|centers| validate_centers(centers, &dimensions, province_count))
            .transpose()?;
        Ok(WorldBuilder::generate_with_resources(
            dimensions,
            map_seeds(seed),
            NoiseConfig {
                elevation_scale: self.elevation_scale,
                moisture_scale: self.moisture_scale,
                ..NoiseConfig::default()
            },
            WarpConfig {
                warp_scale: self.warp_scale,
                warp_intensity: self.warp_intensity,
            },
            ElevationTuningFineConfig {
                dropoff_powi: self.coast_dropoff_power,
                dropoff_multiplyer: self.coast_dropoff_strength,
                final_val_addition: self.elevation_offset,
                ..ElevationTuningFineConfig::default()
            },
            GeneratedLayout {
                voronoi: VoronoiConfig {
                    province_count,
                    iteration_count: self.voronoi_iterations,
                },
                province_centers,
                tile_coast: self.tile_coast,
            },
            resources,
        ))
    }
}

fn validate_centers(
    centers: Vec<Position>,
    dimensions: &WorldDimensions,
    province_count: usize,
) -> Result<Vec<Point>, ScenarioError> {
    if centers.len() != province_count {
        return Err(ScenarioError(
            "generation.province_centers must contain exactly province_count centers".into(),
        ));
    }
    if centers.iter().any(|center| {
        center.x < 0
            || center.y < 0
            || center.x as usize >= dimensions.width
            || center.y as usize >= dimensions.height
    }) {
        return Err(ScenarioError(
            "generation.province_centers must be inside the generated map".into(),
        ));
    }
    if centers.iter().copied().collect::<HashSet<_>>().len() != centers.len() {
        return Err(ScenarioError(
            "generation.province_centers must be unique".into(),
        ));
    }
    Ok(centers
        .into_iter()
        .map(|center| Point(center.x as usize, center.y as usize))
        .collect())
}

fn map_seeds(seed: u64) -> SeedConfig {
    let mut rng = StdRng::seed_from_u64(seed);
    SeedConfig {
        points_seed_option: Some(seed),
        borders_seed_option: Some(rng.random()),
        elevation_seed_option: Some(rng.random()),
        moisture_seed_option: Some(rng.random()),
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
                "wood = 100, grain",
                "unknown = 100, grain",
                "unknown starting material",
            ),
            ("workers = 25", "workers = 51", "invalid staffing target"),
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
    fn scenario_gold_can_be_set_in_the_profile_or_overridden() {
        let source = REFERENCE
            .replace("population = 80", "population = 80\ngold = 450")
            .replace("population = 100", "population = 100\ngold = 6000");
        let config: ScenarioConfig = toml::from_str(&source).unwrap();
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios");
        let simulation = config.build(&base).unwrap().simulation;
        assert_eq!(simulation.settlement(SettlementId(0)).unwrap().gold(), 450);
        assert_eq!(
            simulation.settlement(SettlementId(1)).unwrap().gold(),
            5_000
        );
    }

    #[test]
    fn shared_settlement_start_allows_inline_and_gold_overrides() {
        let source = REFERENCE.replace(
            "rules_directory = \"..\"",
            "rules_directory = \"..\"\nsettlement_start = \"settlement_start.toml\"",
        );
        let mut config: ScenarioConfig = toml::from_str(&source).unwrap();
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios");
        config.settlements[1].start = None;
        config.settlements[1].gold = Some(25);
        let simulation = config.build(&base).unwrap().simulation;
        let inline = simulation.settlement(SettlementId(0)).unwrap();
        let shared = simulation.settlement(SettlementId(1)).unwrap();
        assert_eq!(inline.population(), 80);
        assert_eq!(shared.population(), 100);
        assert_eq!(shared.gold(), 25);
    }

    #[test]
    fn settlement_without_either_start_source_fails_with_its_number() {
        let mut config: ScenarioConfig = toml::from_str(REFERENCE).unwrap();
        config.settlements[1].start = None;
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios");
        let error = config
            .build(&base)
            .err()
            .expect("missing settlement profile");
        assert!(error.to_string().contains("settlement 2:"), "{error}");
    }

    #[test]
    fn generated_maps_are_repeatable_for_the_same_seed() {
        let generate = |seed| {
            MapConfig::Generated {
                width: 24,
                height: 24,
                province_count: 6,
                seed: None,
                generation: GeneratedMapConfig::default(),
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
