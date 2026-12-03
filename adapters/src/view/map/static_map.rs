//! The parts of the map that do not change during a game, copied once so the
//! view can draw without the world, which lives on the simulation thread.
use simulation_core::world::terrain::biome::Biome;
use simulation_core::world::{Point, World};
use std::collections::{BTreeMap, HashMap};

pub struct StaticMap {
    pub width: usize,
    pub height: usize,
    /// Province ID of every tile, row by row.
    pub territory: Vec<usize>,
    pub biomes: Vec<Biome>,
    /// Centre of every province, where its armies are drawn.
    pub centroids: BTreeMap<usize, Point>,
    /// Name of the deposit on a tile.
    pub deposits: HashMap<(usize, usize), String>,
}

impl StaticMap {
    pub fn capture(world: &World) -> Self {
        let map = world.map();
        let (width, height) = map.dimensions();
        let biomes = map
            .terrain
            .iter()
            .map(|area| area.determine_biome())
            .collect();
        let centroids = world
            .provinces()
            .iter()
            .map(|province| (province.id(), province.centroid()))
            .collect();
        let resources = world.resource_catalog();
        let deposits = map
            .deposits()
            .map(|(position, resource)| {
                let name = resources.get(resource).map_or_else(
                    || format!("{resource:?}"),
                    |definition| definition.name().to_owned(),
                );
                ((position.x as usize, position.y as usize), name)
            })
            .collect();
        Self {
            width,
            height,
            territory: map.territory.clone(),
            biomes,
            centroids,
            deposits,
        }
    }

    pub fn province_at(&self, point: Point) -> Option<usize> {
        (point.0 < self.width && point.1 < self.height)
            .then(|| self.territory[point.1 * self.width + point.0])
    }

    pub fn biome_at(&self, point: Point) -> Option<Biome> {
        (point.0 < self.width && point.1 < self.height)
            .then(|| self.biomes[point.1 * self.width + point.0])
    }
}
