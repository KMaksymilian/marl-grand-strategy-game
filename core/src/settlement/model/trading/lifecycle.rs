//! Trade phases of the settlement turn: reservation, caravan departures,
//! market trading with visitors and collection of returns.
use crate::economy::ResourceType;
use crate::intelligence::{MarketObservation, MarketObservationSource, ObservationStrategy};
use crate::settlement::Settlement;
use crate::settlement::turn_report::{
    DispatchedCaravan, MarketTrade, MaterialTotals, ReturnedCaravan, TradeTurnReport,
};
use crate::trade::book::TradeBook;
use crate::trade::caravan::{Caravan, CaravanOutcome, CaravanReturn, CaravanState};
use crate::trade::execution::TradeSide;
use crate::trade::offer::TradeOffer;
use crate::trade::tariff::TariffTerms;
use std::collections::HashMap;

fn totals<'a>(goods: impl IntoIterator<Item = (&'a ResourceType, &'a u32)>) -> MaterialTotals {
    goods
        .into_iter()
        .filter(|(resource, amount)| **resource != ResourceType::Labour && **amount > 0)
        .map(|(resource, &amount)| (resource.clone(), u64::from(amount)))
        .collect()
}

impl Settlement {
    /// Refund gold immediately and hold any materials that the warehouse cannot accept.
    pub(in crate::settlement) fn refund_canceled_order(
        &mut self,
        mut caravan: CaravanReturn,
    ) -> ReturnedCaravan {
        let (goods, gold) = caravan.book.return_resources();
        let mut admitted = totals(&goods);
        let refused = self.inventory_manager.refund(
            goods
                .into_iter()
                .map(|(resource, amount)| (resource, u64::from(amount)))
                .collect(),
        );
        let remaining_offers: HashMap<_, _> = refused
            .into_iter()
            .map(|refusal| {
                *admitted
                    .get_mut(&refusal.resource)
                    .expect("refused return came from escrow") -= refusal.amount;
                (
                    refusal.resource,
                    TradeOffer::sell(
                        u32::try_from(refusal.amount).expect("refund came from stock"),
                        0,
                    ),
                )
            })
            .collect();
        admitted.retain(|_, amount| *amount > 0);
        let credited = self.gold_inventory.credit(gold);
        let receipt = ReturnedCaravan {
            receiver_id: caravan.receiver_id,
            outcome: caravan.outcome,
            trades: vec![],
            cargo: admitted,
            gold: credited,
            gold_overflow: gold - u128::from(credited),
        };
        if !remaining_offers.is_empty() {
            caravan.book = TradeBook::new(0, remaining_offers);
            self.receive_caravan(caravan);
        }
        receipt
    }

    /// Moves stock and gold requested by the published offers into the market book.
    pub(in crate::settlement) fn reserve_market(&mut self, report: &mut TradeTurnReport) {
        self.book.replace_offers(self.fundable_market_offers());
        self.inventory_manager
            .reserve_trade(&mut self.book, &mut self.gold_inventory);
        report.market_reserved = totals(&self.book.goods_for_sale());
        report.market_gold_reserved =
            u64::try_from(self.book.gold()).expect("market reservations come from one treasury");
    }

    /// Releases orders already funded at acceptance, in queue order.
    pub(in crate::settlement) fn realize_caravan_orders(&mut self, report: &mut TradeTurnReport) {
        for order in std::mem::take(&mut self.trade.orders) {
            let cargo = order.into_cargo(self.id);
            report
                .caravans_dispatched
                .push(DispatchedCaravan::from_cargo(&cargo));
            self.trade.dispatched.push(cargo);
        }
    }

    /// Trades the market book with caravans that arrived here; the book is shared equally.
    pub(in crate::settlement) fn trade_with_visitors(
        &mut self,
        visitors: &mut [&mut Caravan],
        report: &mut TradeTurnReport,
        turn: u64,
        province_id: usize,
        tariffs: &HashMap<crate::ids::SettlementId, TariffTerms>,
    ) {
        let mut guests: Vec<&mut Caravan> = visitors
            .iter_mut()
            .filter(|caravan| {
                caravan.state() == CaravanState::Trading && caravan.receiver_id == self.id
            })
            .map(|caravan| &mut **caravan)
            .collect();
        if guests.is_empty() {
            return;
        }
        let snapshot = MarketObservation.observe(
            turn,
            MarketObservationSource {
                market: self.id,
                province_id,
                book: &self.book,
            },
        );
        let log = {
            let mut books: Vec<&mut TradeBook> = guests
                .iter_mut()
                .map(|caravan| caravan.book_mut())
                .collect();
            self.book.trade_with_visitors(&mut books)
        };
        for (caravan, executions) in guests.into_iter().zip(log) {
            let caravan_sender_id = caravan.sender_id;
            let terms = tariffs.get(&caravan_sender_id);
            for execution in &executions {
                let duty = terms.map_or(0, |terms| {
                    let (market, visitor) = terms.duties(execution.units);
                    // The buyer gives up the duty from the goods it bought.
                    let buyer = match execution.side {
                        TradeSide::Bought => &mut self.book,
                        TradeSide::Sold => caravan.book_mut(),
                    };
                    let paid = buyer.pay_duty(&execution.resource, market + visitor);
                    let market = market.min(paid);
                    for (nation, units) in [
                        (terms.market_nation, market),
                        (terms.visitor_nation, paid - market),
                    ] {
                        if units > 0 {
                            *report
                                .duties
                                .entry(nation)
                                .or_default()
                                .entry(execution.resource.clone())
                                .or_default() += u64::from(units);
                        }
                    }
                    paid
                });
                report.market_trades.push(MarketTrade {
                    caravan_sender_id,
                    execution: execution.clone(),
                    duty,
                });
            }
            caravan.finish_trading(executions, snapshot.clone());
        }
    }

    /// Drains the market book and returned caravans. Gold goes straight to the treasury;
    /// goods are returned as one batch that the turn stores together with production.
    pub(in crate::settlement) fn collect_trade_returns(
        &mut self,
        report: &mut TradeTurnReport,
    ) -> HashMap<ResourceType, u64> {
        let mut batch: HashMap<ResourceType, u64> = HashMap::new();
        let mut add = |goods: &HashMap<ResourceType, u32>| {
            for (resource, &amount) in goods {
                if *resource != ResourceType::Labour && amount > 0 {
                    *batch.entry(resource.clone()).or_default() += u64::from(amount);
                }
            }
        };

        report.market_bought = totals(&self.book.bought_goods());
        report.market_unsold = totals(&self.book.goods_for_sale());
        let (goods, gold) = self.book.return_resources();
        add(&goods);
        let credited = self.gold_inventory.credit(gold);
        report.gold_received += credited;
        report.gold_overflow += gold - u128::from(credited);

        let mut refunded = MaterialTotals::new();
        for mut caravan in std::mem::take(&mut self.trade.returning) {
            if caravan.outcome == CaravanOutcome::OrderCanceled {
                let receipt = self.refund_canceled_order(caravan);
                if receipt.cargo.is_empty() && receipt.gold == 0 && receipt.gold_overflow == 0 {
                    continue;
                }
                for (resource, &amount) in &receipt.cargo {
                    *refunded.entry(resource.clone()).or_default() += amount;
                }
                report.gold_received += receipt.gold;
                report.gold_overflow += receipt.gold_overflow;
                report.caravans_returned.push(receipt);
                continue;
            }
            for snapshot in caravan.observations {
                self.remember_observation(snapshot);
            }
            let (goods, gold) = caravan.book.return_resources();
            add(&goods);
            let credited = self.gold_inventory.credit(gold);
            let gold_overflow = gold - u128::from(credited);
            report.gold_received += credited;
            report.gold_overflow += gold_overflow;
            report.caravans_returned.push(ReturnedCaravan {
                receiver_id: caravan.receiver_id,
                outcome: caravan.outcome,
                trades: caravan.trades,
                cargo: totals(&goods),
                gold: credited,
                gold_overflow,
            });
        }

        report.received = refunded;
        for (resource, &amount) in &batch {
            *report.received.entry(resource.clone()).or_default() += amount;
        }
        batch
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ids::SettlementId;
    use crate::intelligence::{Information, InformationSnapshot};
    use crate::settlement::TradeCommandError;
    use crate::test_support::material;
    use crate::trade::caravan::{CaravanOutcome, CaravanReturn};
    use crate::trade::offer::TradeOffer;
    use crate::world::map::Map;
    use crate::world::pathfinding::path_finder::PathFinder;
    use crate::world::terrain::area::Area;
    use std::sync::Arc;

    fn turn(settlement: &mut Settlement) -> crate::settlement::turn_report::TurnReport {
        let map = Map::new(4, 1, vec![Area::new(0.5, 0.5); 4], vec![0; 4]);
        settlement.process_turn_for_test(
            &mut crate::world::settlement_environment::MapSettlementEnvironment::new(
                &map,
                &mut PathFinder::new(4, 1),
                &mut crate::world::territory::TerritoryManager::default(),
            ),
            &mut [],
        )
    }

    #[test]
    fn late_return_keeps_the_newer_market_observation() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        let market = SettlementId(2);
        let snapshot = |observed_turn, province_id| {
            InformationSnapshot::new(
                observed_turn,
                Information::ForeignMarket {
                    market,
                    province_id,
                    offers: Default::default(),
                },
            )
        };
        let latest = snapshot(5, 20);
        for observation in [snapshot(3, 10), latest.clone(), snapshot(4, 10)] {
            settlement.receive_caravan(CaravanReturn {
                receiver_id: market,
                outcome: CaravanOutcome::Traded,
                book: TradeBook::default(),
                trades: vec![],
                observations: vec![observation],
            });
            turn(&mut settlement);
        }
        assert_eq!(
            settlement.known_markets().collect::<Vec<_>>(),
            vec![&latest]
        );
    }

    #[test]
    fn unsold_market_stock_and_gold_return_each_turn_and_stay_published() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        settlement.deposit(material("wood"), 5);
        settlement.deposit_gold(20);
        settlement
            .publish_trade_offers(vec![
                (material("wood"), TradeOffer::sell(8, 2)),
                (material("stone"), TradeOffer::buy(4, 3)),
            ])
            .unwrap();
        for _ in 0..2 {
            let report = turn(&mut settlement);
            assert_eq!(report.trade.market_reserved[&material("wood")], 5);
            assert_eq!(report.trade.market_gold_reserved, 12);
            assert_eq!(report.trade.market_unsold[&material("wood")], 5);
            assert_eq!(report.trade.gold_received, 12);
            assert!(report.inventory.losses.is_empty());
            assert!(report.inventory.is_balanced());
            assert_eq!(settlement.inventory().amount(material("wood")), 5);
            assert_eq!(settlement.gold(), 20);
        }
    }

    #[test]
    fn a_caravan_return_reports_only_gold_credited_to_a_near_full_treasury() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        settlement.gold_inventory.add(u64::MAX - 2);
        settlement.receive_caravan(CaravanReturn {
            receiver_id: SettlementId(2),
            outcome: CaravanOutcome::NoRoute,
            book: TradeBook::new(10, Default::default()),
            trades: vec![],
            observations: vec![],
        });

        let report = turn(&mut settlement);

        assert_eq!(settlement.gold(), u64::MAX);
        assert_eq!(report.trade.gold_received, 2);
        assert_eq!(report.trade.gold_overflow, 8);
        let returned = &report.trade.caravans_returned[0];
        assert_eq!((returned.gold, returned.gold_overflow), (2, 8));
        assert!(report.is_gold_balanced());
    }

    #[test]
    fn caravan_orders_are_funded_before_the_turn_and_depart_in_queue_order() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        settlement.deposit(material("grain"), 10);
        settlement
            .publish_trade_offers(vec![(material("grain"), TradeOffer::sell(6, 1))])
            .unwrap();
        for (receiver, amount) in [(2, 3), (3, 1)] {
            settlement
                .order_caravan_with_usage(
                    SettlementId(receiver),
                    HashMap::from([(material("grain"), TradeOffer::sell(amount, 1))]),
                    crate::settlement::CaravanUsage::default(),
                )
                .unwrap();
        }
        assert_eq!(settlement.inventory().amount(material("grain")), 6);
        assert_eq!(
            settlement.order_caravan_with_usage(
                SettlementId(4),
                HashMap::from([(material("grain"), TradeOffer::sell(1, 1))]),
                crate::settlement::CaravanUsage::default(),
            ),
            Err(TradeCommandError::InsufficientStock {
                resource: material("grain"),
                requested: 1,
                available: 0,
            }),
        );
        let report = turn(&mut settlement);
        let dispatched = &report.trade.caravans_dispatched;
        assert_eq!(dispatched.len(), 2);
        assert_eq!(dispatched[0].receiver_id, SettlementId(2));
        assert_eq!(dispatched[0].cargo[&material("grain")], 3);
        assert_eq!(dispatched[1].receiver_id, SettlementId(3));
        assert_eq!(dispatched[1].cargo[&material("grain")], 1);
        assert_eq!(report.inventory.opening_stock[&material("grain")], 10);
        assert_eq!(report.inventory.trade_reserved[&material("grain")], 10);
        assert!(report.inventory.is_balanced());
        assert_eq!(settlement.inventory().amount(material("grain")), 6);
        assert_eq!(settlement.take_dispatched_caravans().len(), 2);
        assert!(settlement.caravan_orders().is_empty());
    }

    #[test]
    fn funded_market_limits_set_priority_without_invalidating_accepted_caravans() {
        use crate::buildings::passive::TradeLimitBonuses;

        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        let wood = material("wood");
        settlement.deposit(wood.clone(), 10);
        let mut limits = TradeLimitBonuses {
            caravan_slots: 1,
            caravan_cargo: 6,
            offer_slots: 1,
            open_offer_units: 10,
        };
        settlement.set_base_trade_limits(Some(limits));
        settlement
            .publish_trade_offers(vec![(wood.clone(), TradeOffer::sell(10, 1))])
            .unwrap();
        limits.open_offer_units = 4;
        settlement.set_base_trade_limits(Some(limits));
        settlement
            .order_caravan_with_usage(
                SettlementId(2),
                HashMap::from([(wood.clone(), TradeOffer::sell(6, 1))]),
                crate::settlement::CaravanUsage::default(),
            )
            .unwrap();

        limits.caravan_slots = 0;
        settlement.set_base_trade_limits(Some(limits));
        let report = turn(&mut settlement);
        assert_eq!(report.trade.market_reserved[&wood], 4);
        assert_eq!(report.trade.caravans_dispatched[0].cargo[&wood], 6);
        assert!(report.trade.unfunded_caravan_orders.is_empty());
        assert!(report.inventory.is_balanced());
    }

    #[test]
    fn canceled_escrow_refunds_gold_even_when_materials_do_not_fit() {
        let mut settlement = Settlement::new(SettlementId(1), 5, 0, Arc::default());
        let wood = material("wood");
        let stone = material("stone");
        settlement.deposit(wood.clone(), 5);
        settlement.deposit_gold(1);
        settlement
            .order_caravan_with_usage(
                SettlementId(2),
                HashMap::from([
                    (wood.clone(), TradeOffer::sell(5, 1)),
                    (stone.clone(), TradeOffer::buy(1, 1)),
                ]),
                crate::settlement::CaravanUsage::default(),
            )
            .unwrap();
        settlement.deposit(stone.clone(), 5);
        settlement.deposit_gold(u32::MAX);
        settlement.cancel_caravan_orders();
        assert!(settlement.caravan_orders().is_empty());
        assert_eq!(settlement.returning_caravans().len(), 1);
        assert_eq!(settlement.inventory().amount(wood.clone()), 0);
        assert!(turn(&mut settlement).trade.caravans_returned.is_empty());

        assert!(settlement.withdraw(stone.clone(), 3));
        let partial = turn(&mut settlement);
        assert_eq!(partial.inventory.trade_received[&wood], 3);
        assert_eq!(partial.trade.gold_received, 0);
        assert_eq!(
            partial.trade.caravans_returned[0].outcome,
            CaravanOutcome::OrderCanceled
        );
        assert!(partial.inventory.is_balanced());

        assert!(settlement.withdraw(stone, 2));
        let final_refund = turn(&mut settlement);
        assert_eq!(final_refund.inventory.trade_received[&wood], 2);
        assert_eq!(settlement.inventory().amount(wood), 5);
        assert_eq!(settlement.gold(), u64::from(u32::MAX) + 1);
        assert!(final_refund.inventory.is_balanced());
        assert!(settlement.returning_caravans().is_empty());
    }

    fn partially_bought(units: u32, bought: u32, price: u32) -> TradeOffer {
        let mut offer = TradeOffer::buy(units, price);
        if let TradeOffer::Buy(buy) = &mut offer {
            buy.add_bought_amount(bought);
        }
        offer
    }

    #[test]
    fn published_offer_does_not_carry_earlier_purchases() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        settlement.deposit_gold(10);
        settlement
            .publish_trade_offers(vec![(material("wood"), partially_bought(3, 1, 2))])
            .unwrap();
        for _ in 0..3 {
            let report = turn(&mut settlement);
            assert!(report.trade.received.is_empty());
            assert!(report.inventory.is_balanced());
            assert_eq!(settlement.inventory().amount(material("wood")), 0);
            assert_eq!(settlement.gold(), 10);
        }
    }

    #[test]
    fn caravan_order_does_not_carry_earlier_purchases() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        settlement.deposit_gold(10);
        settlement
            .order_caravan_with_usage(
                SettlementId(2),
                HashMap::from([(material("wood"), partially_bought(3, 1, 2))]),
                crate::settlement::CaravanUsage::default(),
            )
            .unwrap();
        turn(&mut settlement);
        let cargo = settlement.take_dispatched_caravans().pop().unwrap();
        assert!(cargo.book.bought_goods().is_empty());
    }

    #[test]
    fn invalid_trade_commands_are_rejected() {
        let mut settlement = Settlement::new(SettlementId(1), 50, 0, Arc::default());
        let labour = HashMap::from([(ResourceType::Labour, TradeOffer::sell(1, 1))]);
        assert_eq!(
            settlement.publish_trade_offers(labour.clone().into_iter().collect()),
            Err(TradeCommandError::LabourIsNotTradable)
        );
        assert_eq!(
            settlement.order_caravan_with_usage(
                SettlementId(2),
                labour,
                crate::settlement::CaravanUsage::default(),
            ),
            Err(TradeCommandError::LabourIsNotTradable)
        );
        let wood = HashMap::from([(material("wood"), TradeOffer::buy(1, 1))]);
        assert_eq!(
            settlement.order_caravan_with_usage(
                SettlementId(1),
                wood,
                crate::settlement::CaravanUsage::default(),
            ),
            Err(TradeCommandError::TradeWithSelf)
        );
        assert_eq!(
            settlement.order_caravan_with_usage(
                SettlementId(2),
                HashMap::from([(material("wood"), TradeOffer::buy(0, 1))]),
                crate::settlement::CaravanUsage::default(),
            ),
            Err(TradeCommandError::ZeroUnits(material("wood")))
        );
        assert_eq!(
            settlement.order_caravan_with_usage(
                SettlementId(2),
                HashMap::new(),
                crate::settlement::CaravanUsage::default(),
            ),
            Err(TradeCommandError::EmptyOrder),
        );
        assert!(settlement.caravan_orders().is_empty());
    }
}
