/// TRADE OFFER
#[derive(Debug)]
pub enum TradeOffer {
    Buy(BuyTradeOffer),
    Sell(SellTradeOffer),
}
impl TradeOffer {
    pub fn calculate_demand(&self) -> TradeDemand {
        match self {
            TradeOffer::Buy(buy_offer) => buy_offer.calculate_demand(),
            TradeOffer::Sell(sell_offer) => sell_offer.calculate_demand(),
        }
    }
}

/// TRADE DEMAND
pub enum TradeDemand {
    Gold(u32),
    ResourceType(u32),
}

/// SELL TRADE OFFER
#[derive(Debug)]
pub struct SellTradeOffer {
    available_units: u32,
    minimal_price_per_unit: u32,
}

impl SellTradeOffer {
    #[cfg(test)]
    pub(crate) fn for_test(available_units: u32, minimal_price_per_unit: u32) -> Self {
        Self {
            available_units,
            minimal_price_per_unit,
        }
    }

    fn calculate_demand(&self) -> TradeDemand {
        TradeDemand::ResourceType(self.available_units)
    }
    pub fn update_sell_resource_amount(&mut self, avaiable_units: u32) {
        self.available_units = avaiable_units;
    }
    pub fn get_amount_to_sell(&self) -> u32 {
        self.available_units
    }
    pub fn consume_avaiable_units(&mut self) -> u32 {
        std::mem::take(&mut self.available_units)
    }
    pub fn get_minimal_price_per_unit(&self) -> u32 {
        self.minimal_price_per_unit
    }
    pub fn subtract_sold_amount(&mut self, units: u32) {
        self.available_units -= units;
    }
}

/// BUY TRADE OFFER
#[derive(Debug)]
pub struct BuyTradeOffer {
    already_bought_units: u32,
    available_units: u32,
    maximum_price_per_unit: u32,
}

impl BuyTradeOffer {
    fn calculate_demand(&self) -> TradeDemand {
        let gold_amount: u32 = self.maximum_price_per_unit * self.available_units;
        TradeDemand::Gold(gold_amount)
    }
    pub fn consume_bought_units(&mut self) -> u32 {
        std::mem::take(&mut self.already_bought_units)
    }
    pub fn get_maximum_price_per_unit(&self) -> u32 {
        self.maximum_price_per_unit
    }
    pub fn get_remaining_amount_to_buy(&self) -> u32 {
        self.available_units
    }
    pub fn add_bought_amount(&mut self, units: u32) {
        self.already_bought_units += units;
        self.available_units -= units;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::economy::ResourceType;
    use crate::trade::book::TradeBook;
    use std::collections::HashMap;

    fn buy_offer(available_units: u32, maximum_price_per_unit: u32) -> TradeOffer {
        TradeOffer::Buy(BuyTradeOffer {
            available_units,
            maximum_price_per_unit,
            already_bought_units: 0,
        })
    }

    #[test]
    fn equal_prices_redistribute_the_remainder_to_either_offer() {
        use ResourceType::{Stone, Wood};

        let mut buyer = TradeBook::new(
            12,
            HashMap::from([(Wood, buy_offer(2, 4)), (Stone, buy_offer(2, 4))]),
        );
        let mut seller = TradeBook::new(
            0,
            HashMap::from([
                (Wood, TradeOffer::Sell(SellTradeOffer::for_test(2, 4))),
                (Stone, TradeOffer::Sell(SellTradeOffer::for_test(2, 4))),
            ]),
        );

        buyer.trade(&mut seller);

        let (purchased, buyer_gold) = buyer.return_resources();
        let (remaining, seller_gold) = seller.return_resources();
        assert!(matches!(
            (purchased[&Wood], purchased[&Stone]),
            (1, 2) | (2, 1)
        ));
        assert_eq!(purchased[&Wood] + remaining[&Wood], 2);
        assert_eq!(purchased[&Stone] + remaining[&Stone], 2);
        assert_eq!((buyer_gold, seller_gold), (0, 12));
    }

    #[test]
    fn trade_accepts_u32_max_when_prices_and_balances_fit() {
        let resource = ResourceType::Wood;
        let mut buyer = TradeBook::new(
            u32::MAX,
            HashMap::from([(resource, buy_offer(u32::MAX, 1))]),
        );
        let mut seller = TradeBook::new(
            0,
            HashMap::from([(
                resource,
                TradeOffer::Sell(SellTradeOffer::for_test(u32::MAX, 1)),
            )]),
        );
        assert_eq!(buyer.calculate_demand(), (HashMap::new(), u32::MAX));

        buyer.trade(&mut seller);

        assert_eq!(
            buyer.return_resources(),
            (HashMap::from([(resource, u32::MAX)]), 0)
        );
        assert_eq!(
            seller.return_resources(),
            (HashMap::from([(resource, 0)]), u32::MAX)
        );
    }

    #[cfg(debug_assertions)]
    #[test]
    #[should_panic(expected = "attempt to add with overflow")]
    fn midpoint_overflows_with_two_large_price_bounds() {
        let resource = ResourceType::Wood;
        let mut buyer = TradeBook::new(1, HashMap::from([(resource, buy_offer(1, u32::MAX))]));
        let mut seller = TradeBook::new(
            0,
            HashMap::from([(
                resource,
                TradeOffer::Sell(SellTradeOffer::for_test(1, u32::MAX)),
            )]),
        );
        buyer.trade(&mut seller);
    }

    #[cfg(debug_assertions)]
    #[test]
    #[should_panic(expected = "attempt to multiply with overflow")]
    fn buy_demand_overflows_when_price_times_quantity_exceeds_u32_max() {
        let book = TradeBook::new(
            0,
            HashMap::from([(ResourceType::Wood, buy_offer(2, u32::MAX))]),
        );
        book.calculate_demand();
    }
}
