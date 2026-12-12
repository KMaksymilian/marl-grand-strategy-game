//! World builder state, initialization and generation pipeline.
mod provinces;
mod terrain;

use super::config::{
    ElevationTuningFineConfig, NoiseConfig, SeedConfig, VoronoiConfig, WarpConfig, WorldDimensions,
};
use super::deposits::DepositGenerationConfig;
use super::noise_manager::NoiseManager;
use super::voronoi::Voronoi;
use crate::economy::ResourceCatalog;
use crate::world::coordinates::Point;
use crate::world::terrain::area::Area;
use crate::world::{Province, World, map::Map};
use std::sync::Arc;

pub struct WorldBuilder {
    map: Map,
    border_noise_manager: NoiseManager,
    elevation_noise_manager: NoiseManager,
    moisture_noise_manager: NoiseManager,
    warp_noise_manager: NoiseManager,
}

pub(crate) struct GeneratedLayout {
    pub voronoi: VoronoiConfig,
    pub province_centers: Option<Vec<Point>>,
    pub tile_coast: bool,
}

impl From<VoronoiConfig> for GeneratedLayout {
    fn from(voronoi: VoronoiConfig) -> Self {
        Self {
            voronoi,
            province_centers: None,
            tile_coast: false,
        }
    }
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
            VoronoiConfig::default().into(),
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
            voronoi_config.into(),
            Arc::new(ResourceCatalog::standard().clone()),
        )
    }

    pub(crate) fn generate_with_resources(
        world_dimensions: WorldDimensions,
        seed_config: SeedConfig,
        noise_config: NoiseConfig,
        warp_config: WarpConfig,
        elevation_tuning_fine_config: ElevationTuningFineConfig,
        layout: GeneratedLayout,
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
        let points = layout.province_centers.unwrap_or_else(|| {
            Voronoi::generate_random_points(
                layout.voronoi.province_count,
                world_dimensions.width,
                world_dimensions.height,
                seed_config.points_seed_option,
            )
        });
        let warp_field = builder.build_border_warp(&world_dimensions, &warp_config);
        let mut provinces = (0..points.len()).map(Province::new).collect::<Vec<_>>();
        builder.build_voronoi(warp_field, &mut provinces, points, &layout.voronoi);
        if !layout.tile_coast {
            builder.edge_alignment(&mut provinces);
        }
        builder.ocean_set();
        if layout.tile_coast {
            builder.partition_tile_coast(&mut provinces);
        }
        let seed = seed_config.points_seed_option.unwrap_or_else(rand::random);
        let deposits = DepositGenerationConfig::for_catalog(seed, &resources);
        let mut world = World::with_resource_catalog(builder.map, provinces, resources);
        world
            .generate_deposits(&deposits)
            .expect("generated terrain and standard ore rules must be valid");
        world
    }
}
