//! Province seeds, warped Voronoi relaxation and coast alignment.
use super::WorldBuilder;
use crate::world::generation::config::{VoronoiConfig, WarpConfig, WorldDimensions};
use crate::world::generation::voronoi::Voronoi;
use crate::world::terrain::elevation::Elevation;
use crate::world::{coordinates::Point, province::Province};
use rayon::prelude::*;

impl WorldBuilder {
    pub(super) fn build_border_warp(
        &self,
        world_dimensions: &WorldDimensions,
        warp_config: &WarpConfig,
    ) -> Vec<(usize, usize)> {
        (0..world_dimensions.height)
            .into_par_iter()
            .flat_map(|y| {
                let mut row = Vec::with_capacity(world_dimensions.width);
                for x in 0..world_dimensions.width {
                    row.push(self.border_noise_manager.get_warp_value(
                        warp_config.warp_scale,
                        warp_config.warp_intensity,
                        (x, y),
                    ));
                }
                row
            })
            .collect()
    }

    pub(super) fn build_voronoi(
        &mut self,
        warp_field: Vec<(usize, usize)>,
        provinces: &mut [Province],
        mut points: Vec<Point>,
        voronoi_config: &VoronoiConfig,
    ) {
        for _ in 0..voronoi_config.iteration_count {
            Voronoi::apply_voronoi(&warp_field, &mut self.map, provinces, &points);
            points = Voronoi::calculate_centroids(provinces);
        }
    }

    pub(super) fn edge_alignment(&mut self, provinces: &mut [Province]) {
        let ocean_level: f32 = Elevation::OCEAN_LEVEL;
        for province in provinces {
            let mut is_ocean: bool = false;
            for &point in province.territory() {
                if self.map.terrain_at(point).unwrap().elevation_val < ocean_level {
                    is_ocean = true;
                    break;
                }
            }
            if is_ocean {
                for &point in province.territory() {
                    self.map.terrain_at_mut(point).unwrap().elevation_val = 0.0;
                }
            }
        }
    }

    pub(super) fn partition_tile_coast(&mut self, provinces: &mut Vec<Province>) {
        let (width, _) = self.map.dimensions();
        let mut ocean = Province::new(provinces.len());
        for province in provinces.iter_mut() {
            province.territory.retain(|&point| {
                let Point(x, y) = point;
                let index = y * width + x;
                if self.map.is_ocean_at_index(index) {
                    self.map.territory[index] = ocean.id;
                    ocean.territory.push(point);
                    return false;
                }
                true
            });
        }
        if !ocean.territory.is_empty() {
            provinces.push(ocean);
        }
    }
}
