//! Bilateral offer matching, funding distribution and transaction execution.
use super::TradeBook;
use crate::domain::economy::ResourceType;
use crate::domain::trade::execution::{TradeExecution, TradeSide};
use crate::domain::trade::offer::TradeOffer;
use std::collections::BTreeMap;

/// Executed units and unit price per resource for one buying direction.
type Executed = BTreeMap<ResourceType, (u32, u32)>;

impl TradeBook {
    /// Matches this book against `other` and returns executed trades seen from `self`.
    pub fn trade(&mut self, other: &mut TradeBook) -> Vec<TradeExecution> {
        // (ResourceType, price_per_unit, max_possible_units)
        let mut my_buying_trade_vector: Vec<(ResourceType, u32, u32)> = Vec::new();
        let mut my_total_cost: u128 = 0;
        let mut other_buying_trade_vector: Vec<(ResourceType, u32, u32)> = Vec::new();
        let mut other_total_cost: u128 = 0;

        for (resource_type, offer) in &self.offers {
            match offer {
                TradeOffer::Buy(buy_offer) => {
                    if let Some(TradeOffer::Sell(sell_offer)) = other.offers.get(resource_type) {
                        let price_min = sell_offer.get_minimal_price_per_unit();
                        let price_max = buy_offer.get_maximum_price_per_unit();
                        if price_min <= price_max {
                            let price_per_unit = u32::midpoint(price_max, price_min);
                            let max_units = buy_offer
                                .get_remaining_amount_to_buy()
                                .min(sell_offer.get_amount_to_sell());

                            if max_units > 0 && price_per_unit > 0 {
                                my_total_cost += u128::from(price_per_unit) * u128::from(max_units);
                                my_buying_trade_vector.push((
                                    resource_type.clone(),
                                    price_per_unit,
                                    max_units,
                                ));
                            }
                        }
                    }
                }
                TradeOffer::Sell(sell_offer) => {
                    if let Some(TradeOffer::Buy(buy_offer)) = other.offers.get(resource_type) {
                        let price_min = sell_offer.get_minimal_price_per_unit();
                        let price_max = buy_offer.get_maximum_price_per_unit();
                        if price_min <= price_max {
                            let price_per_unit = u32::midpoint(price_max, price_min);
                            let max_units = buy_offer
                                .get_remaining_amount_to_buy()
                                .min(sell_offer.get_amount_to_sell());

                            if max_units > 0 && price_per_unit > 0 {
                                other_total_cost +=
                                    u128::from(price_per_unit) * u128::from(max_units);
                                other_buying_trade_vector.push((
                                    resource_type.clone(),
                                    price_per_unit,
                                    max_units,
                                ));
                            }
                        }
                    }
                }
            }
        }

        let mut my_purchases = Executed::new();
        let mut other_purchases = Executed::new();
        let other_earned_gold = Self::transaction(
            my_buying_trade_vector,
            self,
            other,
            my_total_cost,
            &mut my_purchases,
        );
        let my_earned_gold = Self::transaction(
            other_buying_trade_vector,
            other,
            self,
            other_total_cost,
            &mut other_purchases,
        );

        self.gold += my_earned_gold;
        other.gold += other_earned_gold;

        let record = |executed: Executed, side: TradeSide| {
            executed
                .into_iter()
                .map(move |(resource, (units, unit_price))| TradeExecution {
                    resource,
                    units,
                    unit_price,
                    side,
                })
        };
        record(my_purchases, TradeSide::Bought)
            .chain(record(other_purchases, TradeSide::Sold))
            .collect()
    }

    fn transaction(
        mut buying_trade_vector: Vec<(ResourceType, u32, u32)>,
        buy_book: &mut TradeBook,
        sell_book: &mut TradeBook,
        total_cost: u128,
        executed: &mut Executed,
    ) -> u128 {
        if total_cost == 0 || buy_book.gold == 0 {
            return 0;
        }

        // Resource order breaks equal-price ties independently of HashMap order.
        buying_trade_vector.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));

        let initial_gold = buy_book.gold;
        let mut total_gold_spent: u128 = 0;

        for (resource, price_per_unit, remaining_units) in &mut buying_trade_vector {
            let units_to_buy = if initial_gold >= total_cost {
                *remaining_units
            } else {
                (u128::from(*remaining_units) * initial_gold / total_cost) as u32
            };

            if units_to_buy > 0 {
                Self::execute_single_trade(
                    buy_book,
                    sell_book,
                    resource,
                    units_to_buy,
                    *price_per_unit,
                );
                executed
                    .entry(resource.clone())
                    .or_insert((0, *price_per_unit))
                    .0 += units_to_buy;
                *remaining_units -= units_to_buy;
                total_gold_spent += u128::from(units_to_buy) * u128::from(*price_per_unit);
            }
        }

        if initial_gold < total_cost && buy_book.gold > 0 {
            for (resource, price_per_unit, remaining_units) in buying_trade_vector {
                if remaining_units == 0 || buy_book.gold < u128::from(price_per_unit) {
                    continue;
                }
                let affordable_extra = (buy_book.gold / u128::from(price_per_unit))
                    .min(u128::from(remaining_units)) as u32;
                if affordable_extra > 0 {
                    Self::execute_single_trade(
                        buy_book,
                        sell_book,
                        &resource,
                        affordable_extra,
                        price_per_unit,
                    );
                    executed.entry(resource).or_insert((0, price_per_unit)).0 += affordable_extra;
                    total_gold_spent += u128::from(affordable_extra) * u128::from(price_per_unit);
                }
            }
        }

        total_gold_spent
    }

    fn execute_single_trade(
        buy_book: &mut TradeBook,
        sell_book: &mut TradeBook,
        resource: &ResourceType,
        units: u32,
        price: u32,
    ) {
        let cost = u128::from(units) * u128::from(price);
        buy_book.gold -= cost;

        if let Some(TradeOffer::Buy(buy_offer)) = buy_book.offers.get_mut(resource) {
            buy_offer.add_bought_amount(units);
        }

        if let Some(TradeOffer::Sell(sell_offer)) = sell_book.offers.get_mut(resource) {
            sell_offer.subtract_sold_amount(units);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::material;
    use std::collections::HashMap;

    #[test]
    fn limited_gold_at_equal_prices_preserves_legacy_material_priority() {
        let mut buyer = TradeBook::new(
            1,
            HashMap::from([
                (material("wood"), TradeOffer::buy(1, 1)),
                (material("stone"), TradeOffer::buy(1, 1)),
            ]),
        );
        let mut seller = TradeBook::new(
            0,
            HashMap::from([
                (material("wood"), TradeOffer::sell(1, 1)),
                (material("stone"), TradeOffer::sell(1, 1)),
            ]),
        );

        buyer.trade(&mut seller);

        assert_eq!(
            buyer.bought_goods().into_iter().collect::<Vec<_>>(),
            vec![(material("wood"), 1)]
        );
    }

    #[test]
    fn trade_transfers_gold_above_the_old_counter_limit() {
        let wood = material("wood");
        let unit_price = u32::MAX;
        let budget = 2 * u64::from(unit_price);
        let mut buyer = TradeBook::new(
            budget,
            HashMap::from([(wood.clone(), TradeOffer::buy(2, unit_price))]),
        );
        let mut seller =
            TradeBook::new(0, HashMap::from([(wood, TradeOffer::sell(2, unit_price))]));

        let executions = buyer.trade(&mut seller);

        assert_eq!(executions.len(), 1);
        assert_eq!(executions[0].units, 2);
        assert_eq!(executions[0].unit_price, unit_price);
        assert_eq!(buyer.gold(), 0);
        assert_eq!(seller.gold(), u128::from(budget));
    }

    #[test]
    fn executions_report_both_directions_from_the_calling_book() {
        let mut home = TradeBook::new(
            100,
            HashMap::from([
                (material("wood"), TradeOffer::buy(4, 10)),
                (material("stone"), TradeOffer::sell(3, 2)),
            ]),
        );
        let mut visitor = TradeBook::new(
            100,
            HashMap::from([
                (material("wood"), TradeOffer::sell(10, 6)),
                (material("stone"), TradeOffer::buy(5, 4)),
            ]),
        );
        let executed = home.trade(&mut visitor);
        assert_eq!(
            executed,
            vec![
                TradeExecution {
                    resource: material("wood"),
                    units: 4,
                    unit_price: 8,
                    side: TradeSide::Bought,
                },
                TradeExecution {
                    resource: material("stone"),
                    units: 3,
                    unit_price: 3,
                    side: TradeSide::Sold,
                },
            ]
        );
        // 100 - 4 * 8 + 3 * 3
        assert_eq!(home.gold(), 77);
        assert_eq!(visitor.gold(), 123);
    }
}
