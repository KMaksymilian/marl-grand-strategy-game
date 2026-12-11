//! World builder state, initialization and generation pipeline.
mod provinces;
mod terrain;

use super::config::{
    ElevationTuningFineConfig, NoiseConfig, SeedConfig, VoronoiConfig, WarpConfig, WorldDimensions,
};
use super::deposits::DepositGenerationConfig;
use super::noise_manager::NoiseManager;
use crate::economy::ResourceCatalog;
use crate::world::coordinates::Point;
use crate::world::terrain::{area::Area, elevation::Elevation};
use crate::world::{Province, World, map::Map};
use std::sync::Arc;

pub struct WorldBuilder {
    map: Map,
    border_noise_manager: NoiseManager,
    elevation_noise_manager: NoiseManager,
    moisture_noise_manager: NoiseManager,
    warp_noise_manager: NoiseManager,
}

impl WorldBuilder {
    pub fn generate_default() -> World {
        Self::generate_default_with_resources(Arc::new(ResourceCatalog::standard().clone()))
    }

    pub fn generate_default_with_resources(resources: Arc<ResourceCatalog>) -> World {
        Self::generate_with_resources(
            WorldDimensions::default(),
            SeedConfig::default(),
            NoiseConfig::default(),
            WarpConfig::default(),
            ElevationTuningFineConfig::default(),
            VoronoiConfig::default(),
            resources,
        )
    }

    fn new(world_dimensions: &WorldDimensions, seed_config: &SeedConfig) -> WorldBuilder {
        let area_count: usize = world_dimensions.width * world_dimensions.height;
        let terrain: Vec<Area> = vec![Area::default(); area_count];
        let territory: Vec<usize> = vec![0; area_count];
        let map: Map = Map::new(
            world_dimensions.width,
            world_dimensions.height,
            terrain,
            territory,
        );

        WorldBuilder {
            map,
            border_noise_manager: NoiseManager::new(seed_config.borders_seed_option),
            elevation_noise_manager: NoiseManager::new(seed_config.elevation_seed_option),
            moisture_noise_manager: NoiseManager::new(seed_config.moisture_seed_option),
            warp_noise_manager: NoiseManager::new(seed_config.borders_seed_option),
        }
    }

    pub fn generate(
        world_dimensions: WorldDimensions,
        seed_config: SeedConfig,
        noise_config: NoiseConfig,
        warp_config: WarpConfig,
        elevation_tuning_fine_config: ElevationTuningFineConfig,
        voronoi_config: VoronoiConfig,
    ) -> World {
        Self::generate_with_resources(
            world_dimensions,
            seed_config,
            noise_config,
            warp_config,
            elevation_tuning_fine_config,
            voronoi_config,
            Arc::new(ResourceCatalog::standard().clone()),
        )
    }

    pub(crate) fn generate_with_resources(
        world_dimensions: WorldDimensions,
        seed_config: SeedConfig,
        noise_config: NoiseConfig,
        warp_config: WarpConfig,
        elevation_tuning_fine_config: ElevationTuningFineConfig,
        voronoi_config: VoronoiConfig,
        resources: Arc<ResourceCatalog>,
    ) -> World {
        let mut builder: WorldBuilder = WorldBuilder::new(&world_dimensions, &seed_config);
        builder.build_elevation(
            &world_dimensions,
            &noise_config,
            &warp_config,
            &elevation_tuning_fine_config,
        );
        builder.build_moisture(&world_dimensions, &noise_config, &warp_config);
        let (warp_field, mut provinces, points) = builder.build_provinces(
            &world_dimensions,
            &voronoi_config,
            &warp_config,
            &seed_config,
        );
        builder.build_voronoi(warp_field, &mut provinces, points, &voronoi_config);
        builder.edge_alignment(&mut provinces);
        builder.ocean_set();
        builder.finish(provinces, &seed_config, resources)
    }

    pub(crate) fn generate_continental(
        world_dimensions: WorldDimensions,
        seed_config: SeedConfig,
        province_columns: usize,
        province_rows: usize,
        resources: Arc<ResourceCatalog>,
    ) -> World {
        let mut builder = Self::new(&world_dimensions, &seed_config);
        let noise = NoiseConfig {
            elevation_scale: 13.0,
            moisture_scale: 15.0,
            ..NoiseConfig::default()
        };
        let warp = WarpConfig {
            warp_intensity: 2.0,
            ..WarpConfig::default()
        };
        let elevation = ElevationTuningFineConfig {
            dropoff_multiplyer: 0.0,
            final_val_addition: 0.07,
            ..ElevationTuningFineConfig::default()
        };
        builder.build_elevation(&world_dimensions, &noise, &warp, &elevation);
        builder.build_moisture(&world_dimensions, &noise, &warp);
        for area in &mut builder.map.terrain {
            area.elevation_val = area.elevation_val.max(Elevation::OCEAN_LEVEL);
        }

        let provinces = builder.build_province_grid(province_columns, province_rows);
        builder.finish(provinces, &seed_config, resources)
    }

    fn finish(
        self,
        provinces: Vec<Province>,
        seed_config: &SeedConfig,
        resources: Arc<ResourceCatalog>,
    ) -> World {
        let seed = seed_config.points_seed_option.unwrap_or_else(rand::random);
        let deposits = DepositGenerationConfig::for_catalog(seed, &resources);
        let mut world = World::with_resource_catalog(self.map, provinces, resources);
        world
            .generate_deposits(&deposits)
            .expect("generated terrain and standard ore rules must be valid");
        world
    }

    fn build_province_grid(&mut self, columns: usize, rows: usize) -> Vec<Province> {
        let (width, height) = self.map.dimensions();
        // Scenario dimensions fit i32. Widen before multiplying on 32-bit platforms.
        let boundary = |index: usize, dimension: usize, count: usize| {
            (index as u64 * dimension as u64 / count as u64) as usize
        };
        let mut provinces = Vec::with_capacity(columns * rows);
        for row in 0..rows {
            let top = boundary(row, height, rows);
            let bottom = boundary(row + 1, height, rows);
            for column in 0..columns {
                let left = boundary(column, width, columns);
                let right = boundary(column + 1, width, columns);
                let id = row * columns + column;
                let mut province = Province::new(id);
                for y in top..bottom {
                    self.map.territory[y * width + left..y * width + right].fill(id);
                    province
                        .territory
                        .extend((left..right).map(|x| Point(x, y)));
                }
                provinces.push(province);
            }
        }
        provinces
    }
}
