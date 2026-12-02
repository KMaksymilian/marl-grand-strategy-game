use crate::test_support::material;
use simulation_core::buildings::definition::BuildingDefinition;
use simulation_core::domain::intelligence::{Information, MarketOffer, MarketOfferSide};
use simulation_core::economy::ResourceCatalog;
use simulation_core::ids::ProjectId;
use simulation_core::ids::SettlementId;
use simulation_core::settlement::observation::SettlementObservation;
use simulation_core::settlement::{Settlement, projects::ProjectCost};
use simulation_core::simulation::{Simulation, SimulationError};
use simulation_core::trade::offer::TradeOffer;
use simulation_core::world::terrain::area::Area;
use simulation_core::world::territory::TileOccupancy;
use simulation_core::world::{Map, Point, Position, Province, World, WorldError};
use std::collections::HashMap;
use std::sync::Arc;

fn definition() -> Arc<BuildingDefinition> {
    Arc::new(
        BuildingDefinition::new("house", "House", 1, 0, vec![], ProjectCost::default()).unwrap(),
    )
}

fn scenario(capacity: u32) -> World {
    let mut world = World::new(
        Map::new(4, 1, vec![Area::new(0.5, 0.5); 4], vec![10, 10, 20, 20]),
        vec![Province::new(10), Province::new(20)],
    );
    let mut buyer = Settlement::new(SettlementId(1), capacity, 0, Arc::default());
    buyer.deposit_gold(20);
    buyer.deposit(material("wood"), 3);
    let mut priority = ResourceCatalog::standard().materials().to_vec();
    priority.swap(0, 1);
    buyer.set_storage_order(priority).unwrap();
    let mut seller = Settlement::new(SettlementId(2), 100, 0, Arc::default());
    seller.deposit(material("stone"), 4);
    seller
        .publish_trade_offers(vec![(material("stone"), TradeOffer::sell(4, 2))])
        .unwrap();
    // Deliberately reverse insertion order and use non-default capitals.
    world
        .add_settlement_at(20, Position { x: 3, y: 0 }, seller)
        .unwrap();
    world
        .add_settlement_at(10, Position { x: 1, y: 0 }, buyer)
        .unwrap();
    world
        .order_caravan(
            SettlementId(1),
            SettlementId(2),
            HashMap::from([(material("stone"), TradeOffer::buy(4, 2))]),
        )
        .unwrap();
    world
}

#[test]
fn visiting_caravan_records_prefunded_market_offers_even_without_a_trade() {
    for price in [2, 3] {
        let mut world = scenario(100);
        let market = SettlementId(2);
        world
            .publish_trade_offers(
                market,
                vec![(
                    crate::test_support::material("stone"),
                    TradeOffer::sell(6, price),
                )],
            )
            .unwrap();
        let mut simulation = Simulation::new(world).unwrap();

        // Caravans also carry troop observations of their route (MGS-45);
        // only the market snapshots matter here.
        let markets = |caravan: &crate::trade::caravan::Caravan| {
            caravan
                .observations()
                .iter()
                .filter(|snapshot| {
                    matches!(snapshot.information(), Information::ForeignMarket { .. })
                })
                .cloned()
                .collect::<Vec<_>>()
        };
        simulation.step().unwrap();
        assert!(markets(&simulation.world().caravans()[0]).is_empty());

        let report = simulation.step().unwrap();
        let caravan = &simulation.world().caravans()[0];
        let [snapshot] = markets(caravan).try_into().unwrap_or_else(|_| {
            panic!("expected one observation from the market visit");
        });
        assert_eq!(snapshot.observed_turn(), report.turn);
        assert_eq!(
            snapshot.information(),
            &Information::ForeignMarket {
                market,
                province_id: 20,
                offers: [(
                    crate::test_support::material("stone"),
                    MarketOffer {
                        side: MarketOfferSide::Sell,
                        units: 4,
                        unit_price_limit: price,
                    },
                )]
                .into(),
            }
        );
        assert_eq!(caravan.trades().is_empty(), price == 3);
        let sender = SettlementId(1);
        assert!(
            simulation
                .observe(sender)
                .unwrap()
                .trade
                .known_markets
                .is_empty()
        );

        let mut simulation = Simulation::new(simulation.into_world()).unwrap();
        assert_eq!(simulation.current_turn(), report.turn);
        assert_eq!(simulation.step().unwrap().turn, report.turn + 1);
        let observation = simulation.observe(sender).unwrap();
        let known = &observation.trade.known_markets;
        assert_eq!(known.len(), 1);
        assert_eq!(known[0].market, market);
        assert_eq!(known[0].province_id, 20);
        assert_eq!(known[0].observed_turn, report.turn);
        assert_eq!(
            known[0].offers[&crate::test_support::material("stone")].units,
            4
        );
        assert_eq!(
            known[0].offers[&crate::test_support::material("stone")].unit_price_limit,
            price
        );
        assert_eq!(
            known[0].offers[&crate::test_support::material("stone")].side,
            simulation_core::application::commands::settlement::contract::OfferSide::Sell
        );
        assert!(
            simulation
                .observe(market)
                .unwrap()
                .trade
                .known_markets
                .is_empty()
        );
        assert_eq!(
            serde_json::from_str::<SettlementObservation>(&observation.to_json(),).unwrap(),
            observation
        );
    }
}

#[test]
fn construction_and_caravan_trade_use_the_same_settlement_and_balance_stock() {
    let mut world = scenario(100);
    let sender = SettlementId(1);
    let site = Position { x: 1, y: 0 };
    world
        .queue_construction(
            sender,
            ProjectId(7),
            site,
            definition(),
            ProjectCost {
                needed_resources: HashMap::from([(material("wood"), 2)]),
                turn_cost: 1,
            },
        )
        .unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let first = simulation.step().unwrap();
    let report = &first.settlements[&sender];
    assert_eq!(report.inventory.project_consumed[&material("wood")], 2);
    assert_eq!(report.trade.caravans_dispatched.len(), 1);
    assert_eq!(simulation.world().caravans()[0].position(), Point(1, 0));
    assert_eq!(
        simulation.settlement(sender).unwrap().buildings().count(),
        1
    );
    assert!(matches!(
        simulation.world().tile_at(site).unwrap().occupancy(),
        TileOccupancy::Building(_)
    ));
    assert!(
        first
            .settlements
            .values()
            .all(|row| row.inventory.is_balanced())
    );
    for turn in 2..=4 {
        let report = simulation.step().unwrap();
        assert_eq!(report.turn, turn);
        if turn == 2 {
            assert_eq!(simulation.world().caravans()[0].position(), Point(3, 0));
        }
        assert!(
            report
                .settlements
                .values()
                .all(|row| row.inventory.is_balanced() && row.inventory.taxed.is_empty())
        );
    }
    assert_eq!(
        simulation
            .settlement(sender)
            .unwrap()
            .inventory()
            .amount(material("stone")),
        4
    );
    assert_eq!(
        simulation
            .settlement(sender)
            .unwrap()
            .inventory()
            .amount(material("wood")),
        1
    );
    assert_eq!(simulation.settlement(sender).unwrap().gold(), 12);
    assert_eq!(simulation.settlement(SettlementId(2)).unwrap().gold(), 8);
}

#[test]
fn canceling_a_project_preserves_trade_and_return_overflow_is_reported() {
    let mut world = scenario(3);
    let site = Position { x: 1, y: 0 };
    world
        .queue_construction(
            SettlementId(1),
            ProjectId(7),
            site,
            definition(),
            ProjectCost {
                needed_resources: HashMap::from([(material("wood"), 2)]),
                turn_cost: 2,
            },
        )
        .unwrap();
    world.cancel_project(SettlementId(1), ProjectId(7)).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    let mut lost = 0;
    for _ in 0..4 {
        let report = simulation.step().unwrap();
        assert!(
            report
                .settlements
                .values()
                .all(|row| row.inventory.is_balanced())
        );
        lost += report.settlements[&SettlementId(1)]
            .inventory
            .losses
            .iter()
            .map(|loss| loss.amount)
            .sum::<u64>();
    }
    assert_eq!(
        simulation.world().tile_at(site).unwrap().occupancy(),
        TileOccupancy::Empty
    );
    assert!(
        simulation
            .settlement(SettlementId(1))
            .unwrap()
            .active_projects()
            .is_empty()
    );
    assert_eq!(
        simulation
            .settlement(SettlementId(1))
            .unwrap()
            .inventory()
            .amount(material("wood")),
        3
    );
    assert_eq!(lost, 4);
    assert_eq!(simulation.settlement(SettlementId(2)).unwrap().gold(), 8);
}

#[test]
fn invalid_membership_blocks_the_turn_without_consuming_accepted_escrow() {
    let mut world = scenario(100);
    let site = Position { x: 0, y: 0 };
    world
        .queue_construction(
            SettlementId(1),
            ProjectId(7),
            site,
            definition(),
            ProjectCost {
                needed_resources: HashMap::from([(material("wood"), 2)]),
                turn_cost: 1,
            },
        )
        .unwrap();
    world.set_tile_province(site, 20).unwrap();
    let mut simulation = Simulation::new(world).unwrap();
    assert!(matches!(
        simulation.step(),
        Err(SimulationError::World {
            settlement_id: SettlementId(1),
            error: WorldError::SettlementOutsideProvince { .. },
        })
    ));
    assert_eq!(simulation.current_turn(), 0);
    assert!(simulation.world().caravans().is_empty());
    let world = simulation.world();
    let sender = world.settlement(SettlementId(1)).unwrap();
    assert_eq!(sender.gold(), 12);
    assert_eq!(sender.caravan_orders().len(), 1);
    assert_eq!(
        world
            .settlement(SettlementId(1))
            .unwrap()
            .inventory()
            .amount(material("wood")),
        3
    );
    assert_eq!(
        world.settlement(SettlementId(1)).unwrap().active_projects()[0]
            .remaining_cost()
            .turn_cost,
        1
    );
}
