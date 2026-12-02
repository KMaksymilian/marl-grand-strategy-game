use crate::world::{
    coordinates::Point,
    map::Map,
    pathfinding::{a_star::AStar, dijkstra_flood::DijkstraFlood, path_finder::PathFinder},
    province::Province,
};
pub struct World {
    pub map: Map,
    pub provinces: Vec<Province>,
}

impl World {
    pub fn new(map: Map, provinces: Vec<Province>) -> World {
        World { map, provinces }
    }

    pub fn map(&self) -> &Map {
        &self.map
    }

    pub fn provinces(&self) -> &[Province] {
        &self.provinces
    }

    /// Returns the centroid of the province at this position in the province list.
    pub fn centroid(&self, index: usize) -> Point {
        self.provinces[index].centroid()
    }

    pub fn path_between(
        &self,
        finder: &mut PathFinder,
        Point(start_x, start_y): Point,
        Point(end_x, end_y): Point,
    ) -> Option<Vec<Point>> {
        AStar::a_star(self.map(), finder, (start_x, start_y), (end_x, end_y))
    }

    /// Returns reachable land tiles for an in-bounds origin and matching search buffer.
    pub fn reachable_from(
        &self,
        finder: &mut PathFinder,
        Point(x, y): Point,
        budget: u32,
    ) -> Vec<Point> {
        DijkstraFlood::dijkstra_flood(self.map(), finder, (x, y), budget)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::world::terrain::area::Area;

    #[test]
    fn map_reads_keep_raster_ids_and_province_order_distinct() {
        let world = World::new(
            Map::new(
                3,
                2,
                vec![Area::new(0.5, 0.5); 6],
                vec![42, 42, 7, 42, 7, 7],
            ),
            vec![
                Province {
                    id: 7,
                    territory: vec![Point(2, 0), Point(1, 1), Point(2, 1)],
                },
                Province {
                    id: 42,
                    territory: vec![Point(0, 0), Point(1, 0), Point(0, 1)],
                },
            ],
        );
        assert_eq!(world.map().dimensions(), (3, 2));
        assert_eq!(world.map().province_id_at(Point(0, 0)), Some(42));
        assert_eq!(world.map().province_id_at(Point(3, 0)), None);
        assert!(world.map().terrain_at(Point(3, 0)).is_none());
        assert_eq!(world.provinces()[0].id(), 7);
        assert_eq!(
            world.provinces()[1].territory(),
            &[Point(0, 0), Point(1, 0), Point(0, 1)]
        );
        assert_eq!(world.centroid(0), Point(1, 0));
        assert_eq!(world.centroid(1), Point(0, 0));
    }

    #[test]
    fn world_queries_use_the_existing_path_and_reachability_searches() {
        let mut terrain = vec![Area::new(0.5, 0.5); 6];
        terrain[1].elevation_val = 0.0;
        let world = World::new(Map::new(3, 2, terrain, vec![0; 6]), vec![]);
        let mut finder = PathFinder::new(3, 2);
        let start = Point(0, 0);
        let end = Point(2, 0);
        assert_eq!(
            world.path_between(&mut finder, start, end),
            Some(vec![start, Point(1, 1), end])
        );
        assert_eq!(
            world.reachable_from(&mut finder, start, 14),
            vec![start, Point(0, 1), Point(1, 1)]
        );
        assert_eq!(world.path_between(&mut finder, start, Point(1, 0)), None);
        assert!(
            world
                .reachable_from(&mut finder, Point(1, 0), 14)
                .is_empty()
        );
    }
}
