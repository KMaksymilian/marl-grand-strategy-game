//! Customs duties (gameplay specification §8.3): every trade between a
//! caravan and a market of different nations gives up the relation's tariff
//! from the goods the buyer receives, half to each nation's stock, each half
//! multiplied by that nation's decree `tariff_multiplier`.
mod common;
use common::material;
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::nation::decree::DecreeId;
use simulation_core::settlement::Settlement;
use simulation_core::simulation::{NationAction, NationDecision, Simulation, SimulationTurnReport};
use simulation_core::trade::offer::TradeOffer;
use simulation_core::world::terrain::area::Area;
use simulation_core::world::{Map, Position, Province, World};
use std::collections::HashMap;
use std::sync::Arc;

const SELLER: SettlementId = SettlementId(1);
const BUYER: SettlementId = SettlementId(2);
const FIRST: NationId = NationId(0);
const SECOND: NationId = NationId(1);

/// SELLER (province 1, x = 0) and BUYER (province 2, x = 5) on grassland.
/// SELLER founds nation 0; BUYER founds nation 1, or joins nation 0 when
/// `same_nation`. The buyer's market buys up to 100 wood at 5 gold.
fn world(same_nation: bool) -> World {
    let map = Map::new(6, 1, vec![Area::new(0.5, 0.45); 6], vec![1, 1, 1, 2, 2, 2]);
    let mut world = World::new(map, vec![Province::new(1), Province::new(2)]);
    let mut seller = Settlement::new(SELLER, 10_000, 0, Arc::default());
    seller.deposit(material("wood"), 100);
    let mut buyer = Settlement::new(BUYER, 10_000, 0, Arc::default());
    buyer.deposit_gold(1_000);
    buyer
        .publish_trade_offers(vec![(material("wood"), TradeOffer::buy(100, 5))])
        .unwrap();
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, seller)
        .unwrap();
    if same_nation {
        world.add_settlement_to_nation(FIRST, 2, buyer).unwrap();
    } else {
        world
            .add_settlement_at(2, Position { x: 5, y: 0 }, buyer)
            .unwrap();
    }
    for nation in [FIRST, SECOND] {
        let _ = world.deposit_nation_gold(nation, 10_000);
    }
    world
}

fn sell_wood(world: &mut World) {
    world
        .order_caravan(
            SELLER,
            BUYER,
            HashMap::from([(material("wood"), TradeOffer::sell(100, 5))]),
        )
        .unwrap();
}

/// Runs turns until the caravan traded; returns that turn's report.
fn trade(simulation: &mut Simulation) -> SimulationTurnReport {
    for _ in 0..5 {
        let report = simulation.step().unwrap();
        for settlement in report.settlements.values() {
            assert!(settlement.inventory.is_balanced());
        }
        if !report.settlements[&BUYER].trade.market_trades.is_empty() {
            return report;
        }
    }
    panic!("the caravan never traded");
}

fn stock(simulation: &Simulation, nation: NationId) -> u32 {
    simulation
        .world()
        .nation(nation)
        .unwrap()
        .stock()
        .amount(material("wood"))
}

fn received(simulation: &Simulation) -> u32 {
    simulation
        .settlement(BUYER)
        .unwrap()
        .inventory()
        .amount(material("wood"))
}

#[test]
fn trade_within_one_nation_pays_no_duty() {
    let mut world = world(true);
    sell_wood(&mut world);
    let mut simulation = Simulation::new(world).unwrap();
    assert_eq!(
        simulation.observe(SELLER).unwrap().trade_partners[0].tariff_rate,
        0.0
    );
    let report = trade(&mut simulation);
    assert_eq!(report.settlements[&BUYER].trade.market_trades[0].duty, 0);
    assert!(report.settlements[&BUYER].trade.duties.is_empty());
    assert_eq!(received(&simulation), 100);
    assert_eq!(stock(&simulation, FIRST), 0);
}

#[test]
fn neutral_nations_each_take_half_of_the_tariff_from_the_buyer() {
    let mut world = world(false);
    sell_wood(&mut world);
    let mut simulation = Simulation::new(world).unwrap();
    let partner = simulation.observe(SELLER).unwrap().trade_partners[0];
    assert!((partner.tariff_rate - 0.2).abs() < 1e-6);

    let report = trade(&mut simulation);
    let trade = &report.settlements[&BUYER].trade;
    assert_eq!(trade.market_trades[0].execution.units, 100);
    assert_eq!(trade.market_trades[0].duty, 20);
    assert_eq!(trade.duties[&FIRST][&material("wood")], 10);
    assert_eq!(trade.duties[&SECOND][&material("wood")], 10);
    // The buyer paid for 100 and received 80.
    assert_eq!(received(&simulation), 80);
    assert_eq!(simulation.settlement(BUYER).unwrap().gold(), 500);
    assert_eq!(stock(&simulation, FIRST), 10);
    assert_eq!(stock(&simulation, SECOND), 10);
    for nation in [FIRST, SECOND] {
        let taxes = &report.nations[&nation].taxes;
        assert_eq!(taxes.tariffs_received[&material("wood")], 10);
        assert!(taxes.tariffs_lost.is_empty());
    }
}

#[test]
fn each_nation_multiplies_its_own_half_by_its_decrees() {
    let mut world = world(false);
    world.deposit_nation_gold(SECOND, 10_000).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    // Protectionism in the buyer's nation: its half doubles (10% → 20%).
    simulation
        .queue_nation_decision(NationDecision::new(
            SECOND,
            vec![NationAction::EnactDecree {
                decree: DecreeId::new("protectionism").unwrap(),
            }],
        ))
        .unwrap();
    simulation.step().unwrap();
    let mut world = simulation.into_world();
    sell_wood(&mut world);
    let mut simulation = Simulation::new(world).unwrap();
    let partner = simulation.observe(SELLER).unwrap().trade_partners[0];
    assert!((partner.tariff_rate - 0.3).abs() < 1e-6);
    let report = trade(&mut simulation);
    let trade = &report.settlements[&BUYER].trade;
    assert_eq!(trade.market_trades[0].duty, 30);
    assert_eq!(trade.duties[&FIRST][&material("wood")], 10);
    assert_eq!(trade.duties[&SECOND][&material("wood")], 20);
    assert_eq!(received(&simulation), 70);
}

#[test]
fn a_caravan_that_buys_abroad_brings_home_its_goods_less_the_duty() {
    // The market of BUYER sells; a caravan of SELLER buys 50 wood.
    let map = Map::new(6, 1, vec![Area::new(0.5, 0.45); 6], vec![1, 1, 1, 2, 2, 2]);
    let mut world = World::new(map, vec![Province::new(1), Province::new(2)]);
    let mut home = Settlement::new(SELLER, 10_000, 0, Arc::default());
    home.deposit_gold(1_000);
    let mut market = Settlement::new(BUYER, 10_000, 0, Arc::default());
    market.deposit(material("wood"), 50);
    market
        .publish_trade_offers(vec![(material("wood"), TradeOffer::sell(50, 2))])
        .unwrap();
    world
        .add_settlement_at(1, Position { x: 0, y: 0 }, home)
        .unwrap();
    world
        .add_settlement_at(2, Position { x: 5, y: 0 }, market)
        .unwrap();
    world
        .order_caravan(
            SELLER,
            BUYER,
            HashMap::from([(material("wood"), TradeOffer::buy(50, 2))]),
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let report = trade(&mut simulation);
    assert_eq!(report.settlements[&BUYER].trade.market_trades[0].duty, 10);
    for _ in 0..5 {
        let report = simulation.step().unwrap();
        assert!(report.settlements[&SELLER].inventory.is_balanced());
        if let Some(caravan) = report.settlements[&SELLER].trade.caravans_returned.first() {
            assert_eq!(caravan.cargo[&material("wood")], 40);
            assert_eq!(
                simulation
                    .settlement(SELLER)
                    .unwrap()
                    .inventory()
                    .amount(material("wood")),
                40
            );
            return;
        }
    }
    panic!("the caravan never came back");
}
