use crate::world::coordinates::Point;
use crate::world::map::Map;
use crate::world::pathfinding::path_finder::PathFinder;
use std::cmp::Reverse;
use std::collections::BinaryHeap;

pub struct DijkstraFlood;

impl DijkstraFlood {
    pub fn dijkstra_flood(
        map: &Map,
        path_finder: &mut PathFinder,
        start: (usize, usize),
        budget: u32,
    ) -> Vec<Point> {
        if start.0 >= map.width
            || start.1 >= map.height
            || !path_finder.matches_map(map)
            || map.is_ocean_at_index(PathFinder::point_to_idx(start, map.width))
        {
            return Vec::new();
        }

        let mut zone: Vec<Point> = Vec::new();
        let mut open_set: BinaryHeap<Reverse<(u32, (usize, usize))>> = BinaryHeap::new();

        path_finder.begin(map, start);
        open_set.push(Reverse((0, start)));

        while let Some(Reverse((current_cost, current))) = open_set.pop() {
            let current_idx = PathFinder::point_to_idx(current, map.width);
            if path_finder.is_closed(current_idx) {
                continue;
            }
            path_finder.close(current_idx);
            zone.push(Point(current.0, current.1));

            for (neighbor, step) in PathFinder::land_neighbors(map, current) {
                let neighbor_idx = PathFinder::point_to_idx(neighbor, map.width);
                if path_finder.is_closed(neighbor_idx) {
                    continue;
                }

                let g_score = current_cost.saturating_add(PathFinder::move_cost(
                    map,
                    current_idx,
                    neighbor_idx,
                    step,
                ));
                if g_score > budget {
                    continue;
                }

                if path_finder.try_relax(neighbor_idx, g_score, current_idx) {
                    open_set.push(Reverse((g_score, neighbor)));
                }
            }
        }

        zone
    }
}
