use crate::ids::SettlementId;
use crate::intelligence::InformationSnapshot;
use crate::trade::book::TradeBook;
use crate::trade::execution::TradeExecution;
use crate::world::pathfinding::{a_star::AStar, path_finder::PathFinder};
use crate::world::{Map, Point};
use serde::Serialize;
/// Tiles a caravan moves per turn without decrees, unless
/// `configuration.toml` sets `economy.caravan_speed`.
pub const DEFAULT_CARAVAN_SPEED: usize = 10;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum CaravanState {
    TravelTo,
    Trading,
    TravelBack,
    Back,
}

/// An ordered sequence of map steps between departure and destination.
#[derive(Debug)]
pub struct CaravanRoute {
    points: Vec<Point>,
}

impl CaravanRoute {
    /// Validates endpoints and adjacency. Traversability is the route provider's responsibility.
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

/// How a caravan's journey ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CaravanOutcome {
    /// Reached the receiver and traded (possibly zero executions).
    Traded,
    /// No settlement with the receiver ID existed when the caravan arrived or left.
    ReceiverMissing,
    /// No route between sender and receiver; the caravan never left.
    NoRoute,
    /// The sender canceled a funded order before departure.
    OrderCanceled,
    /// The two nations are at war or under an embargo (§8.1): the caravan did
    /// not leave, or turned back at the receiver without trading.
    TradeBlocked,
}

/// Funded book leaving a settlement, before a route is assigned.
#[derive(Debug, Clone)]
pub struct CaravanCargo {
    pub sender_id: SettlementId,
    pub receiver_id: SettlementId,
    pub book: TradeBook,
}

/// Book carried back to the sender, with the trades made on the journey.
#[derive(Debug, Clone)]
pub struct CaravanReturn {
    pub receiver_id: SettlementId,
    pub outcome: CaravanOutcome,
    pub book: TradeBook,
    /// Executions seen from the caravan (sender) side.
    pub trades: Vec<TradeExecution>,
    pub observations: Vec<InformationSnapshot>,
}

impl CaravanReturn {
    /// Cargo that never travelled, returned unchanged.
    pub fn undelivered(cargo: CaravanCargo, outcome: CaravanOutcome) -> Self {
        Self {
            receiver_id: cargo.receiver_id,
            outcome,
            book: cargo.book,
            trades: Vec::new(),
            observations: Vec::new(),
        }
    }
}

#[derive(Debug)]
pub struct Caravan {
    pub sender_id: SettlementId,
    pub receiver_id: SettlementId,
    current_position: Point,
    current_position_idx: usize,
    caravan_state: CaravanState,
    path: Vec<Point>,
    book: TradeBook,
    trades: Vec<TradeExecution>,
    observations: Vec<InformationSnapshot>,
    /// Why the caravan turned back without trading; None when it traded.
    aborted: Option<CaravanOutcome>,
    /// Tiles passed since the last troop observation, in order (MGS-45).
    passed: Vec<Point>,
}

impl Caravan {
    /// Build a route between explicit map points; return None if no route exists.
    /// Participant IDs are carried as identity data and are not used as map indices.
    pub fn new(
        map: &Map,
        path_finder: &mut PathFinder,
        sender_id: SettlementId,
        receiver_id: SettlementId,
        start: Point,
        end: Point,
        book: TradeBook,
    ) -> Option<Caravan> {
        let route = Self::plan_route(map, path_finder, start, end)?;
        Some(Self::from_route(sender_id, receiver_id, route, book))
    }

    /// Like `new`, but hands the cargo back when no route exists so nothing is lost.
    pub fn from_cargo(
        map: &Map,
        path_finder: &mut PathFinder,
        cargo: CaravanCargo,
        start: Point,
        end: Point,
    ) -> Result<Caravan, CaravanCargo> {
        match Self::plan_route(map, path_finder, start, end) {
            Some(route) => Ok(Self::from_cargo_route(cargo, route)),
            None => Err(cargo),
        }
    }

    fn plan_route(
        map: &Map,
        path_finder: &mut PathFinder,
        start: Point,
        end: Point,
    ) -> Option<CaravanRoute> {
        let points = AStar::a_star(map, path_finder, (start.0, start.1), (end.0, end.1))?;
        CaravanRoute::from_points(start, end, points)
    }

    /// Assigns a validated route to funded cargo without requiring map access.
    pub(crate) fn from_cargo_route(cargo: CaravanCargo, route: CaravanRoute) -> Self {
        Self::from_route(cargo.sender_id, cargo.receiver_id, route, cargo.book)
    }

    /// Creates a caravan at the first point of a prepared route.
    pub fn from_route(
        sender_id: SettlementId,
        receiver_id: SettlementId,
        route: CaravanRoute,
        book: TradeBook,
    ) -> Self {
        let path = route.points;
        Self {
            sender_id,
            receiver_id,
            current_position: path[0],
            current_position_idx: 0,
            caravan_state: CaravanState::TravelTo,
            path,
            book,
            trades: Vec::new(),
            observations: Vec::new(),
            aborted: None,
            passed: Vec::new(),
        }
    }

    pub fn state(&self) -> CaravanState {
        self.caravan_state
    }

    pub fn position(&self) -> Point {
        self.current_position
    }

    pub fn book(&self) -> &TradeBook {
        &self.book
    }

    /// Trades made so far, seen from the caravan side.
    pub fn trades(&self) -> &[TradeExecution] {
        &self.trades
    }

    pub fn observations(&self) -> &[InformationSnapshot] {
        &self.observations
    }

    /// Keeps an observation for delivery to the sender on return.
    pub(crate) fn record_observation(&mut self, snapshot: InformationSnapshot) {
        self.observations.push(snapshot);
    }

    /// The tiles passed since the last call, the current one included: the
    /// caravan's route of this turn, for its troop observations.
    pub(crate) fn take_passed(&mut self) -> Vec<Point> {
        let mut passed = std::mem::take(&mut self.passed);
        if passed.last() != Some(&self.current_position) {
            passed.push(self.current_position);
        }
        passed
    }

    /// Moves `speed` tiles (at least one) along the route.
    pub fn travel(&mut self, speed: usize) {
        let speed = speed.max(1);
        match self.caravan_state {
            CaravanState::TravelTo => self.travel_to(speed),
            CaravanState::TravelBack => self.travel_back(speed),
            _ => {}
        }
    }

    pub(crate) fn book_mut(&mut self) -> &mut TradeBook {
        &mut self.book
    }

    /// Records executions seen from the receiver's book and starts the way home.
    pub(crate) fn finish_trading(
        &mut self,
        receiver_side: Vec<TradeExecution>,
        market_observation: InformationSnapshot,
    ) {
        if self.caravan_state == CaravanState::Trading {
            self.record_observation(market_observation);
            self.trades
                .extend(receiver_side.iter().map(TradeExecution::mirrored));
            self.caravan_state = CaravanState::TravelBack;
        }
    }

    /// Turns back without trading: the receiver does not exist
    /// (`ReceiverMissing`) or the nations block trade (`TradeBlocked`).
    pub(crate) fn abort_trading(&mut self, outcome: CaravanOutcome) {
        if self.caravan_state == CaravanState::Trading {
            self.aborted = Some(outcome);
            self.caravan_state = CaravanState::TravelBack;
        }
    }

    pub(crate) fn try_into_return(self) -> Result<CaravanReturn, Box<Self>> {
        if self.caravan_state != CaravanState::Back {
            return Err(Box::new(self));
        }
        Ok(CaravanReturn {
            receiver_id: self.receiver_id,
            outcome: self.aborted.unwrap_or(CaravanOutcome::Traded),
            book: self.book,
            trades: self.trades,
            observations: self.observations,
        })
    }

    /// Moves to a path index, remembering every tile on the way.
    fn step_to(&mut self, index: usize) {
        let from = self.current_position_idx;
        let tiles: Vec<Point> = if index >= from {
            self.path[from + 1..=index].to_vec()
        } else {
            self.path[index..from].iter().rev().copied().collect()
        };
        self.passed.extend(tiles);
        self.current_position_idx = index;
        self.current_position = self.path[index];
    }

    fn travel_to(&mut self, speed: usize) {
        if self.current_position_idx + speed < self.path.len() - 1 {
            self.step_to(self.current_position_idx + speed);
        } else {
            self.step_to(self.path.len() - 1);
            self.caravan_state = CaravanState::Trading;
        }
    }
    fn travel_back(&mut self, speed: usize) {
        if self.current_position_idx > speed {
            self.step_to(self.current_position_idx - speed);
        } else {
            self.step_to(0);
            self.caravan_state = CaravanState::Back;
        }
    }
}

/// Owns the caravans scheduled to move together in registration order.
#[derive(Default, Debug)]
pub(crate) struct CaravanFleet {
    caravans: Vec<Caravan>,
}

impl CaravanFleet {
    pub(crate) fn add(&mut self, caravan: Caravan) {
        self.caravans.push(caravan);
    }

    pub(crate) fn caravans(&self) -> &[Caravan] {
        &self.caravans
    }

    pub(crate) fn caravans_mut(&mut self) -> &mut [Caravan] {
        &mut self.caravans
    }

    /// Moves every caravan by its speed, given by sender.
    pub(crate) fn advance(&mut self, speed: impl Fn(SettlementId) -> usize) {
        for caravan in &mut self.caravans {
            caravan.travel(speed(caravan.sender_id));
        }
    }

    pub(crate) fn take_returned(&mut self) -> Vec<Caravan> {
        let (returned, travelling) = std::mem::take(&mut self.caravans)
            .into_iter()
            .partition(|caravan| caravan.state() == CaravanState::Back);
        self.caravans = travelling;
        returned
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::world::terrain::area::Area;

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
    fn fleet_advances_each_caravan_once_in_registration_order() {
        let mut fleet = CaravanFleet::default();
        for (sender_id, end_x) in [(700, 11), (300, 2)] {
            let points = (0..=end_x).map(|x| Point(x, 0)).collect();
            let route = CaravanRoute::from_points(Point(0, 0), Point(end_x, 0), points).unwrap();
            fleet.add(Caravan::from_route(
                SettlementId(sender_id),
                SettlementId(100),
                route,
                TradeBook::default(),
            ));
        }

        fleet.advance(|_| DEFAULT_CARAVAN_SPEED);

        let [first, second] = fleet.caravans() else {
            panic!("expected both registered caravans");
        };
        assert_eq!(first.sender_id, SettlementId(700));
        assert_eq!(first.position(), Point(10, 0));
        assert_eq!(first.state(), CaravanState::TravelTo);
        assert_eq!(second.sender_id, SettlementId(300));
        assert_eq!(second.position(), Point(2, 0));
        assert_eq!(second.state(), CaravanState::Trading);
    }

    #[test]
    fn construction_uses_explicit_endpoints_without_a_world_or_province_lookup() {
        let map = Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![0; 3]);
        let mut finder = PathFinder::new(3, 1);
        let caravan = Caravan::new(
            &map,
            &mut finder,
            SettlementId(100),
            SettlementId(200),
            Point(0, 0),
            Point(2, 0),
            TradeBook::default(),
        )
        .unwrap();
        assert_eq!(caravan.sender_id, SettlementId(100));
        assert_eq!(caravan.receiver_id, SettlementId(200));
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
                    SettlementId(100),
                    SettlementId(200),
                    Point(0, 0),
                    end,
                    TradeBook::default(),
                )
                .is_none()
            );
        }
    }

    #[test]
    fn unreachable_cargo_is_handed_back() {
        let mut map = Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![0; 3]);
        map.terrain[1].elevation_val = 0.0;
        let mut finder = PathFinder::new(3, 1);
        let cargo = CaravanCargo {
            sender_id: SettlementId(1),
            receiver_id: SettlementId(2),
            book: TradeBook::new(7, Default::default()),
        };
        let cargo =
            Caravan::from_cargo(&map, &mut finder, cargo, Point(0, 0), Point(2, 0)).unwrap_err();
        assert_eq!(cargo.book.gold(), 7);
    }

    #[test]
    fn short_round_trip_returns_home_without_underflow() {
        let map = Map::new(5, 1, vec![Area::new(0.5, 0.5); 5], vec![0; 5]);
        let mut finder = PathFinder::new(5, 1);
        let mut caravan = Caravan::new(
            &map,
            &mut finder,
            SettlementId(1),
            SettlementId(2),
            Point(0, 0),
            Point(4, 0),
            TradeBook::default(),
        )
        .unwrap();
        caravan.travel(DEFAULT_CARAVAN_SPEED);
        assert_eq!(caravan.state(), CaravanState::Trading);
        assert_eq!(caravan.position(), Point(4, 0));
        let observation = InformationSnapshot::new(
            2,
            crate::intelligence::Information::ForeignMarket {
                market: SettlementId(2),
                province_id: 0,
                offers: Default::default(),
            },
        );
        caravan.finish_trading(Vec::new(), observation.clone());
        assert_eq!(caravan.state(), CaravanState::TravelBack);
        let mut caravan = *caravan.try_into_return().unwrap_err();
        assert_eq!(caravan.state(), CaravanState::TravelBack);
        caravan.travel(DEFAULT_CARAVAN_SPEED);
        assert_eq!(caravan.state(), CaravanState::Back);
        assert_eq!(caravan.position(), Point(0, 0));
        let returned = caravan.try_into_return().unwrap();
        assert_eq!(returned.outcome, CaravanOutcome::Traded);
        assert_eq!(returned.observations, vec![observation]);
    }
}
