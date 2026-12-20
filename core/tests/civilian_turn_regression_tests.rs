mod common;

use common::material;
use simulation_core::buildings::{
    Building,
    definition::{BuildingBehavior, BuildingDefinition},
};
use simulation_core::ids::{BuildingId, SettlementId};
use simulation_core::settlement::decision::{OfferSide, OfferSpec};
use simulation_core::settlement::happiness::HappinessRules;
use simulation_core::settlement::projects::ProjectCost;
use simulation_core::settlement::turn_report::CaravanDepartureRoute;
use simulation_core::settlement::{NeedRegistry, NeedTier, Settlement};
use simulation_core::simulation::{SettlementAction, SettlementDecision, Simulation};
use simulation_core::trade::{caravan::CaravanOutcome, execution::TradeSide};
use simulation_core::world::{
    Map, Position, Province, World, pathfinding::path_finder::PathFinder, terrain::area::Area,
};
use std::collections::HashMap;
use std::sync::Arc;

const BUYER: SettlementId = SettlementId(1);
const SELLER: SettlementId = SettlementId(2);
const QUARRY: BuildingId = BuildingId(1);
const BUYER_OPENING_GOLD: u32 = 1_000;
const STONE_PER_DELIVERY: u32 = 100;
const STONE_PRICE: u32 = 2;

fn two_settlement_world() -> World {
    let mut world = World::new(
        Map::new(4, 1, vec![Area::new(0.5, 0.5); 4], vec![10, 10, 20, 20]),
        vec![Province::new(10), Province::new(20)],
    );
    world
        .set_happiness_rules(
            HappinessRules::from_toml(include_str!("../../settlement_happiness.toml")).unwrap(),
        )
        .unwrap();
    let needs = Arc::new(NeedRegistry::new(vec![
        NeedTier {
            min_population: 1,
            needs_per_capita: HashMap::from([(material("wood"), 1)]),
        },
        NeedTier {
            min_population: 100,
            needs_per_capita: HashMap::from([(material("stone"), 1)]),
        },
    ]));
    let mut buyer = Settlement::new(BUYER, 2_000, 91, needs);
    buyer.deposit(material("wood"), 1_000);
    buyer.deposit_gold(BUYER_OPENING_GOLD);
    world
        .add_settlement_at(10, Position { x: 1, y: 0 }, buyer)
        .unwrap();
    let seller = Settlement::new(SELLER, 2_000, 100, Arc::default());
    let seller_capital = Position { x: 3, y: 0 };
    world.add_settlement_at(20, seller_capital, seller).unwrap();
    let quarry = BuildingDefinition::new(
        "quarry",
        "Quarry",
        1,
        1,
        vec![BuildingBehavior::production(
            vec![],
            vec![(material("stone"), 200)],
        )],
        ProjectCost::default(),
    )
    .unwrap();
    world
        .add_building(
            SELLER,
            Building::new(QUARRY, seller_capital, Arc::new(quarry)),
            &mut PathFinder::new(4, 1),
        )
        .unwrap();
    world
}

fn stone_offer(side: OfferSide) -> OfferSpec {
    OfferSpec {
        resource: material("stone"),
        side,
        units: STONE_PER_DELIVERY,
        price_per_unit: STONE_PRICE,
    }
}

#[test]
fn produced_goods_traded_by_caravan_meet_a_new_need_and_restore_growth() {
    let mut simulation = Simulation::new(two_settlement_world()).unwrap();
    let stone = material("stone");
    assert!(
        !simulation
            .observe(BUYER)
            .unwrap()
            .needs_per_turn
            .contains_key(&stone)
    );
    simulation
        .queue_decision(SettlementDecision::new(
            SELLER,
            vec![SettlementAction::SetBuildingWorkers {
                building_id: QUARRY,
                workers: 1,
            }],
        ))
        .unwrap();

    let production = simulation.step().unwrap();
    assert!(production.decisions[0].results[0].is_applied());
    assert_eq!(
        production.settlements[&SELLER].inventory.produced[&stone],
        200
    );
    assert_eq!(production.settlements[&SELLER].inventory.taxed[&stone], 20);
    assert_eq!(simulation.settlement(BUYER).unwrap().population(), 100);
    assert_eq!(
        simulation.observe(BUYER).unwrap().needs_per_turn[&stone],
        100
    );

    simulation
        .queue_decision(SettlementDecision::new(
            SELLER,
            vec![SettlementAction::PublishMarketOffers {
                offers: vec![stone_offer(OfferSide::Sell)],
            }],
        ))
        .unwrap();
    simulation
        .queue_decision(SettlementDecision::new(
            BUYER,
            vec![SettlementAction::OrderCaravan {
                receiver_id: SELLER,
                offers: vec![stone_offer(OfferSide::Buy)],
            }],
        ))
        .unwrap();

    let departure = simulation.step().unwrap();
    assert!(
        departure
            .decisions
            .iter()
            .all(|d| d.results[0].is_applied())
    );
    let buyer_report = &departure.settlements[&BUYER];
    let [caravan] = buyer_report.trade.caravans_dispatched.as_slice() else {
        panic!("expected one caravan departure");
    };
    let price = u64::from(STONE_PRICE) * u64::from(STONE_PER_DELIVERY);
    assert_eq!(caravan.route, Some(CaravanDepartureRoute::Routed));
    assert_eq!(caravan.gold, price);
    assert_eq!(buyer_report.happiness.as_ref().unwrap().score, 50.0);

    let market = simulation.step().unwrap();
    let [sale] = market.settlements[&SELLER].trade.market_trades.as_slice() else {
        panic!("expected one sale at the destination market");
    };
    assert_eq!(sale.caravan_sender_id, BUYER);
    assert_eq!(sale.execution.side, TradeSide::Sold);
    assert_eq!(sale.execution.resource, stone);
    assert_eq!(sale.execution.units, STONE_PER_DELIVERY);
    assert_eq!(sale.execution.total_price(), price);
    let market_observation = simulation.observe(SELLER).unwrap().last_turn.unwrap();
    assert_eq!(market_observation.market_trades, 1);
    assert_eq!(
        market_observation.market_trade_units[&stone],
        u64::from(STONE_PER_DELIVERY)
    );
    let [execution] = market_observation.market_executions.as_slice() else {
        panic!("expected one host market execution");
    };
    assert_eq!(execution.caravan_sender_id, BUYER);
    assert_eq!(execution.resource, stone);
    assert_eq!(execution.units, STONE_PER_DELIVERY);
    assert_eq!(execution.side, OfferSide::Sell);
    assert_eq!(
        simulation
            .settlement(BUYER)
            .unwrap()
            .inventory()
            .amount(stone.clone()),
        0
    );

    let delivery = simulation.step().unwrap();
    let buyer_report = &delivery.settlements[&BUYER];
    let [returned_caravan] = buyer_report.trade.caravans_returned.as_slice() else {
        panic!("expected one caravan to unload");
    };
    assert_eq!(returned_caravan.outcome, CaravanOutcome::Traded);
    assert_eq!(returned_caravan.trades, vec![sale.execution.mirrored()]);
    let sender_observation = simulation.observe(BUYER).unwrap().last_turn.unwrap();
    assert!(sender_observation.market_executions.is_empty());
    assert_eq!(sender_observation.market_trades, 0);
    assert_eq!(
        buyer_report.inventory.trade_received[&stone],
        u64::from(STONE_PER_DELIVERY)
    );
    assert_eq!(
        simulation
            .settlement(BUYER)
            .unwrap()
            .inventory()
            .amount(stone.clone()),
        STONE_PER_DELIVERY
    );

    let consumption = simulation.step().unwrap();
    let buyer_report = &consumption.settlements[&BUYER];
    assert_eq!(buyer_report.consumption.satisfaction_percent, 1.0);
    assert_eq!(
        buyer_report.inventory.population_consumed[&stone],
        u64::from(STONE_PER_DELIVERY)
    );
    let happiness = buyer_report.happiness.as_ref().unwrap();
    assert_eq!(happiness.score, 100.0);
    assert_eq!(happiness.demographics.closing_population, 110);
    assert_eq!(simulation.settlement(BUYER).unwrap().population(), 110);

    let turns = [production, departure, market, delivery, consumption];
    for turn in &turns {
        for report in turn.settlements.values() {
            assert!(report.inventory.is_balanced(), "turn {}", turn.turn);
            assert!(report.is_gold_balanced(), "turn {}", turn.turn);
        }
    }
    let regular_income = |id| {
        turns
            .iter()
            .map(|turn| {
                turn.settlements[&id]
                    .happiness
                    .as_ref()
                    .unwrap()
                    .gold_credited
            })
            .sum::<u64>()
    };
    assert_eq!(
        simulation.settlement(BUYER).unwrap().gold(),
        u64::from(BUYER_OPENING_GOLD) + regular_income(BUYER) - price
    );
    assert_eq!(
        simulation.settlement(SELLER).unwrap().gold(),
        regular_income(SELLER) + price
    );
}
