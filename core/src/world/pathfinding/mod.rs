pub mod a_star;
pub mod dijkstra_flood;
pub mod path_finder;

use self::{a_star::AStar, path_finder::PathFinder};
use super::{coordinates::Position, map::Map};

/// Returns the directed movement cost in A* units for the current map.
pub(super) fn map_route_cost(
    map: &Map,
    finder: &mut PathFinder,
    start: Position,
    end: Position,
) -> Option<u32> {
    let start = (
        usize::try_from(start.x).ok()?,
        usize::try_from(start.y).ok()?,
    );
    let end = (usize::try_from(end.x).ok()?, usize::try_from(end.y).ok()?);
    AStar::travel_cost(map, finder, start, end)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::world::terrain::area::Area;

    #[test]
    fn query_preserves_both_directions_and_reads_the_current_topology() {
        let mut map = Map::new(
            3,
            1,
            vec![
                Area::new(0.5, 0.5),
                Area::new(0.501, 0.5),
                Area::new(0.501, 0.5),
            ],
            vec![0; 3],
        );
        let mut finder = PathFinder::new(3, 1);
        let low = Position { x: 0, y: 0 };
        let high = Position { x: 2, y: 0 };
        let uphill = AStar::travel_cost(&map, &mut finder, (0, 0), (2, 0));
        let downhill = AStar::travel_cost(&map, &mut finder, (2, 0), (0, 0));
        assert!(uphill.unwrap() > downhill.unwrap());
        assert_eq!(map_route_cost(&map, &mut finder, low, high), uphill);
        assert_eq!(map_route_cost(&map, &mut finder, high, low), downhill);
        assert_eq!(map_route_cost(&map, &mut finder, low, low), Some(0));

        map.terrain[1].elevation_val = 0.0;
        assert_eq!(map_route_cost(&map, &mut finder, low, high), None);
        assert_eq!(map_route_cost(&map, &mut finder, high, low), None);
        let water = Position { x: 1, y: 0 };
        assert_eq!(map_route_cost(&map, &mut finder, low, water), None);
        assert_eq!(map_route_cost(&map, &mut finder, water, low), None);
    }

    #[test]
    fn query_rejects_invalid_endpoints_and_wrong_search_buffer_shape() {
        let map = Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![0; 2]);
        let valid = Position { x: 0, y: 0 };
        let mut finder = PathFinder::new(2, 1);
        for invalid in [
            Position { x: -1, y: 0 },
            Position { x: 0, y: -1 },
            Position { x: 2, y: 0 },
            Position { x: 0, y: 1 },
        ] {
            assert_eq!(map_route_cost(&map, &mut finder, invalid, valid), None);
            assert_eq!(map_route_cost(&map, &mut finder, valid, invalid), None);
        }
        let mut wrong_shape = PathFinder::new(1, 2);
        assert_eq!(map_route_cost(&map, &mut wrong_shape, valid, valid), None);
    }
}
