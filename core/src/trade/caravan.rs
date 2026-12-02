use crate::trade::book::TradeBook;
use crate::world::pathfinding::{a_star::AStar, path_finder::PathFinder};
use crate::world::{Map, Point};
const MOVE_SPEED: usize = 10;

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum CaravanState {
    TravelTo,
    Trading,
    TravelBack,
    Back,
}

/// An ordered sequence of map steps between the caravan's departure and destination.
#[derive(Debug)]
pub struct CaravanRoute {
    points: Vec<Point>,
}

impl CaravanRoute {
    /// Checks endpoints and step adjacency. The route provider supplies points
    /// that are traversable on its current topology.
    pub fn from_points(start: Point, end: Point, points: Vec<Point>) -> Option<Self> {
        if points.first() != Some(&start) || points.last() != Some(&end) {
            return None;
        }
        let adjacent_steps = points.windows(2).all(|step| {
            let dx = step[0].0.abs_diff(step[1].0);
            let dy = step[0].1.abs_diff(step[1].1);
            (dx, dy) != (0, 0) && dx <= 1 && dy <= 1
        });
        adjacent_steps.then_some(Self { points })
    }
}

pub struct Caravan {
    pub sender_id: usize,
    pub receiver_id: usize,
    current_position: Point,
    current_position_idx: usize,
    caravan_state: CaravanState,
    path: Vec<Point>,
    book: TradeBook,
}

impl Caravan {
    /// Plans a route between explicit map points, returning `None` if unreachable.
    /// Participant IDs are carried as identity data.
    pub fn new(
        map: &Map,
        path_finder: &mut PathFinder,
        sender_id: usize,
        receiver_id: usize,
        start: Point,
        end: Point,
        book: TradeBook,
    ) -> Option<Caravan> {
        let points = AStar::a_star(map, path_finder, (start.0, start.1), (end.0, end.1))?;
        let route = CaravanRoute::from_points(start, end, points)?;
        Some(Self::from_route(sender_id, receiver_id, route, book))
    }

    /// Creates a caravan at the first point of a prepared route.
    pub fn from_route(
        sender_id: usize,
        receiver_id: usize,
        route: CaravanRoute,
        book: TradeBook,
    ) -> Self {
        Self {
            sender_id,
            receiver_id,
            current_position: route.points[0],
            current_position_idx: 0,
            caravan_state: CaravanState::TravelTo,
            path: route.points,
            book,
        }
    }
    pub fn travel(&mut self) {
        match self.caravan_state {
            CaravanState::TravelTo => self.travel_to(),
            CaravanState::TravelBack => self.travel_back(),
            _ => {}
        }
    }
    pub fn trade(&mut self, book: &mut TradeBook) {
        if self.caravan_state == CaravanState::Trading {
            book.trade(&mut self.book);
            self.caravan_state = CaravanState::TravelBack;
        }
    }
    fn travel_to(&mut self) {
        if self.current_position_idx + MOVE_SPEED < self.path.len() - 1 {
            self.current_position_idx += MOVE_SPEED;
            self.current_position = self.path[self.current_position_idx];
        } else {
            self.current_position_idx = self.path.len() - 1;
            self.current_position = self.path[self.current_position_idx];
            self.caravan_state = CaravanState::Trading;
        }
    }
    fn travel_back(&mut self) {
        if 0 < self.current_position_idx - MOVE_SPEED {
            self.current_position_idx -= MOVE_SPEED;
            self.current_position = self.path[self.current_position_idx];
        } else {
            self.current_position_idx = 0;
            self.current_position = self.path[self.current_position_idx];
            self.caravan_state = CaravanState::Back;
        }
    }
}

/// Owns the caravans scheduled to move together, in registration order.
#[derive(Default)]
pub struct CaravanFleet {
    caravans: Vec<Caravan>,
}

impl CaravanFleet {
    pub fn add(&mut self, caravan: Caravan) {
        self.caravans.push(caravan);
    }

    pub fn caravans(&self) -> &[Caravan] {
        &self.caravans
    }

    pub fn get_mut(&mut self, index: usize) -> Option<&mut Caravan> {
        self.caravans.get_mut(index)
    }

    pub fn advance(&mut self) {
        for caravan in &mut self.caravans {
            caravan.travel();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::world::terrain::area::Area;

    #[test]
    #[cfg(debug_assertions)]
    #[should_panic(expected = "attempt to subtract with overflow")]
    fn short_return_route_currently_underflows() {
        let map = Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![0; 3]);
        let mut finder = PathFinder::new(3, 1);
        let mut caravan = Caravan::new(
            &map,
            &mut finder,
            100,
            200,
            Point(0, 0),
            Point(2, 0),
            TradeBook::default(),
        )
        .unwrap();
        caravan.travel();
        caravan.trade(&mut TradeBook::default());
        assert_eq!(caravan.caravan_state, CaravanState::TravelBack);
        caravan.travel();
    }

    #[test]
    fn fleet_advances_each_caravan_once_in_registration_order() {
        let mut fleet = CaravanFleet::default();
        for (sender_id, end_x) in [(700, 11), (300, 2)] {
            let points = (0..=end_x).map(|x| Point(x, 0)).collect();
            let route = CaravanRoute::from_points(Point(0, 0), Point(end_x, 0), points).unwrap();
            fleet.add(Caravan::from_route(
                sender_id,
                100,
                route,
                TradeBook::default(),
            ));
        }

        fleet.advance();

        let [first, second] = fleet.caravans() else {
            panic!("expected both registered caravans");
        };
        assert_eq!(first.sender_id, 700);
        assert_eq!(first.current_position, Point(10, 0));
        assert_eq!(first.caravan_state, CaravanState::TravelTo);
        assert_eq!(second.sender_id, 300);
        assert_eq!(second.current_position, Point(2, 0));
        assert_eq!(second.caravan_state, CaravanState::Trading);
    }

    #[test]
    fn construction_uses_explicit_endpoints_without_a_world_or_province_lookup() {
        let map = Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![0; 3]);
        let mut finder = PathFinder::new(3, 1);
        let caravan = Caravan::new(
            &map,
            &mut finder,
            100,
            200,
            Point(0, 0),
            Point(2, 0),
            TradeBook::default(),
        )
        .unwrap();
        assert_eq!(caravan.sender_id, 100);
        assert_eq!(caravan.receiver_id, 200);
        assert_eq!(caravan.current_position, Point(0, 0));
        assert_eq!(caravan.path, vec![Point(0, 0), Point(1, 0), Point(2, 0)]);
        assert_eq!(caravan.caravan_state, CaravanState::TravelTo);
    }

    #[test]
    fn construction_returns_none_for_unreachable_or_invalid_endpoints() {
        let mut map = Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![0; 3]);
        map.terrain[1].elevation_val = 0.0;
        let mut finder = PathFinder::new(3, 1);
        for end in [Point(2, 0), Point(1, 0), Point(3, 0)] {
            assert!(
                Caravan::new(
                    &map,
                    &mut finder,
                    100,
                    200,
                    Point(0, 0),
                    end,
                    TradeBook::default(),
                )
                .is_none()
            );
        }
    }

    #[test]
    fn prepared_route_requires_matching_endpoints_and_adjacent_steps() {
        let start = Point(0, 0);
        let middle = Point(1, 0);
        let end = Point(2, 1);
        for points in [
            vec![],
            vec![middle, end],
            vec![start, middle],
            vec![start, end],
            vec![start, middle, middle, end],
        ] {
            assert!(CaravanRoute::from_points(start, end, points).is_none());
        }
        assert!(CaravanRoute::from_points(start, end, vec![start, middle, end]).is_some());
    }

    #[test]
    fn same_endpoint_is_a_single_point_and_arrives_on_first_advance() {
        let point = Point(1, 0);
        let map = Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![0; 2]);
        let mut finder = PathFinder::new(2, 1);
        let mut caravan = Caravan::new(
            &map,
            &mut finder,
            100,
            200,
            point,
            point,
            TradeBook::default(),
        )
        .unwrap();
        assert_eq!(caravan.path, vec![point]);
        assert_eq!(caravan.caravan_state, CaravanState::TravelTo);
        caravan.travel();
        assert_eq!(caravan.current_position, point);
        assert_eq!(caravan.caravan_state, CaravanState::Trading);
    }
}
