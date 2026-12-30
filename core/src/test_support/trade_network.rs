//! Caravan scenarios driven by the global turn and real settlement capitals.
use crate::ids::SettlementId;
use crate::settlement::Settlement;
use crate::settlement::turn_report::{CaravanDepartureRoute, InventoryLoss, InventoryLossStage};
use crate::simulation::{Simulation, SimulationTurnReport};
use crate::test_support::material;
use crate::trade::caravan::{CaravanOutcome, CaravanState};
use crate::trade::execution::{TradeExecution, TradeSide};
use crate::trade::offer::TradeOffer;
use crate::world::terrain::area::Area;
use crate::world::{Map, Point, Position, Province, World};
use std::collections::HashMap;
use std::sync::Arc;

const WIDTH: usize = 64;
const HEIGHT: usize = 4;
const FIRST: SettlementId = SettlementId(1);
const SECOND: SettlementId = SettlementId(2);
const MARKET: SettlementId = SettlementId(3);

fn world<const N: usize>(settlements: [(Settlement, usize); N]) -> World {
    let columns = (0..WIDTH)
        .map(|column| {
            settlements
                .iter()
                .min_by_key(|(_, capital)| column.abs_diff(*capital))
                .unwrap()
                .0
                .id()
                .0 as usize
        })
        .collect::<Vec<_>>();
    let map = Map::new(
        WIDTH,
        HEIGHT,
        vec![Area::new(0.5, 0.5); WIDTH * HEIGHT],
        columns.repeat(HEIGHT),
    );
    let provinces = settlements
        .iter()
        .map(|(settlement, _)| Province::new(settlement.id().0 as usize))
        .collect();
    let mut world = World::new(map, provinces);
    for (settlement, x) in settlements {
        world
            .add_settlement_at(
                settlement.id().0 as usize,
                Position { x: x as i32, y: 0 },
                settlement,
            )
            .unwrap();
    }
    world
}

fn settlement(id: SettlementId, capacity: u32) -> Settlement {
    Settlement::new(id, capacity, 0, Arc::default())
}

fn run_until_idle(simulation: &mut Simulation) -> Vec<SimulationTurnReport> {
    let mut history = Vec::new();
    for _ in 0..20 {
        history.push(simulation.step().unwrap());
        if simulation.world().caravans().is_empty()
            && simulation
                .settlements()
                .all(|settlement| settlement.returning_caravans().is_empty())
        {
            return history;
        }
    }
    panic!("caravans did not finish");
}

fn assert_balanced(report: &SimulationTurnReport) {
    assert!(
        report
            .settlements
            .values()
            .all(|row| row.inventory.is_balanced())
    );
}

#[test]
fn caravan_sells_abroad_and_brings_gold_home() {
    let mut seller = settlement(FIRST, 100);
    let mut buyer = settlement(SECOND, 100);
    seller.deposit(material("wood"), 10);
    buyer.deposit_gold(100);
    buyer
        .publish_trade_offers(vec![(material("wood"), TradeOffer::buy(6, 10))])
        .unwrap();
    let mut world = world([(seller, 0), (buyer, 25)]);
    world
        .order_caravan(
            FIRST,
            SECOND,
            HashMap::from([(material("wood"), TradeOffer::sell(8, 4))]),
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let history = run_until_idle(&mut simulation);
    history.iter().for_each(assert_balanced);

    let dispatched = &history[0].settlements[&FIRST].trade.caravans_dispatched;
    assert_eq!(dispatched.len(), 1);
    assert_eq!(dispatched[0].cargo[&material("wood")], 8);

    let market: Vec<_> = history
        .iter()
        .flat_map(|report| &report.settlements[&SECOND].trade.market_trades)
        .collect();
    assert_eq!(market.len(), 1);
    assert_eq!(market[0].caravan_sender_id, FIRST);
    assert_eq!(
        market[0].execution,
        TradeExecution {
            resource: material("wood"),
            units: 6,
            unit_price: 7,
            side: TradeSide::Bought,
        }
    );

    let returned: Vec<_> = history
        .iter()
        .flat_map(|report| &report.settlements[&FIRST].trade.caravans_returned)
        .collect();
    assert_eq!(returned.len(), 1);
    assert_eq!(returned[0].outcome, CaravanOutcome::Traded);
    assert_eq!(returned[0].gold, 42);
    assert_eq!(returned[0].cargo[&material("wood")], 2);
    assert_eq!(returned[0].trades[0].side, TradeSide::Sold);

    let seller = simulation.settlement(FIRST).unwrap();
    let buyer = simulation.settlement(SECOND).unwrap();
    assert_eq!(seller.gold(), 42);
    assert_eq!(seller.inventory().amount(material("wood")), 4);
    assert_eq!(buyer.gold(), 58);
    assert_eq!(buyer.inventory().amount(material("wood")), 6);
}

#[test]
fn two_caravans_at_one_market_share_it_equally() {
    let mut first = settlement(FIRST, 100);
    let mut second = settlement(SECOND, 100);
    let mut market = settlement(MARKET, 100);
    for buyer in [&mut first, &mut second] {
        buyer.deposit_gold(100);
    }
    market.deposit(material("grain"), 8);
    market
        .publish_trade_offers(vec![(material("grain"), TradeOffer::sell(8, 3))])
        .unwrap();
    let mut world = world([(first, 0), (second, 40), (market, 20)]);
    for buyer in [FIRST, SECOND] {
        world
            .order_caravan(
                buyer,
                MARKET,
                HashMap::from([(material("grain"), TradeOffer::buy(10, 3))]),
            )
            .unwrap();
    }

    let mut simulation = Simulation::new(world).unwrap();
    let history = run_until_idle(&mut simulation);
    history.iter().for_each(assert_balanced);
    let market_trades: Vec<_> = history
        .iter()
        .flat_map(|report| &report.settlements[&MARKET].trade.market_trades)
        .collect();
    assert_eq!(market_trades.len(), 2);
    assert!(market_trades.iter().all(|trade| trade.execution.units == 4));
    for buyer in [FIRST, SECOND] {
        let settlement = simulation.settlement(buyer).unwrap();
        assert_eq!(settlement.inventory().amount(material("grain")), 4);
        assert_eq!(settlement.gold(), 88);
    }
    assert_eq!(simulation.settlement(MARKET).unwrap().gold(), 24);
}

#[test]
fn goods_that_do_not_fit_on_return_are_reported_as_lost() {
    let mut sender = settlement(FIRST, 10);
    sender.deposit(material("stone"), 10);
    let mut world = world([(sender, 0), (settlement(SECOND, 100), 5)]);
    world
        .order_caravan(
            FIRST,
            SECOND,
            HashMap::from([(material("stone"), TradeOffer::sell(10, 1))]),
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    // Refill the warehouse after dispatch, before the caravan returns.
    let first = simulation.step().unwrap();
    assert_eq!(
        first.settlements[&FIRST].inventory.trade_reserved[&material("stone")],
        10
    );
    let mut world = simulation.into_world();
    world.deposit_settlement_material_for_test(FIRST, material("wood"), 7);
    let mut simulation = Simulation::new(world).unwrap();

    let history = run_until_idle(&mut simulation);
    let report = history
        .iter()
        .map(|report| &report.settlements[&FIRST])
        .find(|report| !report.trade.caravans_returned.is_empty())
        .unwrap();
    assert_eq!(
        report.trade.caravans_returned[0].cargo[&material("stone")],
        10
    );
    assert!(report.inventory.losses.contains(&InventoryLoss {
        resource: material("stone"),
        amount: 7,
        stage: InventoryLossStage::Warehouse,
    }));
    assert!(report.inventory.is_balanced());
    assert_eq!(
        simulation
            .settlement(FIRST)
            .unwrap()
            .inventory()
            .amount(material("stone")),
        3
    );
}

#[test]
fn cargo_without_route_or_receiver_comes_back_next_turn() {
    let mut sender = settlement(FIRST, 100);
    sender.deposit_gold(60);
    let missing = SettlementId(9);
    let offers = HashMap::from([(material("wood"), TradeOffer::buy(10, 3))]);
    // Exercise recovery from a pre-funded order with a participant missing.
    sender
        .order_caravan_with_usage(
            missing,
            offers.clone(),
            crate::settlement::CaravanUsage::default(),
        )
        .unwrap();
    let mut world = world([(sender, 0), (settlement(SECOND, 100), 5)]);
    for y in 0..HEIGHT {
        world
            .set_tile_terrain(Position { x: 2, y: y as i32 }, Area::new(0.0, 0.5))
            .unwrap();
    }
    world.order_caravan(FIRST, SECOND, offers).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let first = simulation.step().unwrap();
    let trade = &first.settlements[&FIRST].trade;
    assert_eq!(trade.caravans_dispatched.len(), 2);
    assert!(trade.unfunded_caravan_orders.is_empty());
    assert_eq!(
        trade
            .caravans_dispatched
            .iter()
            .map(|cargo| cargo.route)
            .collect::<Vec<_>>(),
        vec![
            Some(CaravanDepartureRoute::ReceiverMissing),
            Some(CaravanDepartureRoute::NoRoute)
        ]
    );
    assert!(simulation.world().caravans().is_empty());

    let second = simulation.step().unwrap();
    let returned = &second.settlements[&FIRST].trade.caravans_returned;
    assert_eq!(returned.len(), 2);
    assert_eq!(returned[0].outcome, CaravanOutcome::ReceiverMissing);
    assert_eq!(returned[1].outcome, CaravanOutcome::NoRoute);
    assert_eq!(simulation.settlement(FIRST).unwrap().gold(), 60);
}

#[test]
fn caravan_moves_on_the_world_map_and_trades_only_on_arrival() {
    let mut seller = settlement(FIRST, 100);
    let mut buyer = settlement(SECOND, 100);
    seller.deposit(material("wood"), 10);
    buyer.deposit_gold(100);
    buyer
        .publish_trade_offers(vec![(material("wood"), TradeOffer::buy(10, 5))])
        .unwrap();
    let mut world = world([(seller, 0), (buyer, 25)]);
    world
        .order_caravan(
            FIRST,
            SECOND,
            HashMap::from([(material("wood"), TradeOffer::sell(10, 5))]),
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let expected = [
        (CaravanState::TravelTo, Point(0, 0), 0),
        (CaravanState::TravelTo, Point(10, 0), 0),
        (CaravanState::TravelTo, Point(20, 0), 0),
        (CaravanState::TravelBack, Point(25, 0), 1),
        (CaravanState::TravelBack, Point(15, 0), 0),
        (CaravanState::TravelBack, Point(5, 0), 0),
    ];
    for (index, (state, position, trades)) in expected.into_iter().enumerate() {
        let report = simulation.step().unwrap();
        let caravans = simulation.world().caravans();
        assert_eq!(caravans.len(), 1, "turn {}", index + 1);
        assert_eq!(caravans[0].state(), state, "turn {}", index + 1);
        assert_eq!(caravans[0].position(), position, "turn {}", index + 1);
        assert_eq!(
            report.settlements[&SECOND].trade.market_trades.len(),
            trades,
            "turn {}",
            index + 1
        );
        assert_balanced(&report);
    }
    assert_eq!(
        simulation
            .settlement(FIRST)
            .unwrap()
            .inventory()
            .amount(material("wood")),
        0
    );
    // The two settlements belong to neutral nations: the buyer gives up the
    // 20% customs duty, one unit to each nation's stock (§8.3).
    assert_eq!(
        simulation
            .settlement(SECOND)
            .unwrap()
            .inventory()
            .amount(material("wood")),
        8
    );
    for nation in simulation.world().nations().iter() {
        assert_eq!(nation.stock().amount(material("wood")), 1);
    }
    assert_eq!(simulation.settlement(FIRST).unwrap().gold(), 0);
    assert_eq!(simulation.world().caravans()[0].book().gold(), 50);

    let report = simulation.step().unwrap();
    assert!(simulation.world().caravans().is_empty());
    assert_eq!(report.settlements[&FIRST].trade.caravans_returned.len(), 1);
    assert_eq!(report.settlements[&FIRST].trade.trade_count(), 1);
    assert_eq!(simulation.settlement(FIRST).unwrap().gold(), 50);
    assert_eq!(simulation.settlement(SECOND).unwrap().gold(), 50);
}
