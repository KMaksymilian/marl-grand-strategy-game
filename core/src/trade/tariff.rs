//! Customs duties (gameplay specification §8.3): an in-kind share of every
//! trade between a caravan and a market of different nations.
//!
//! The relation's tariff is the whole duty of a trade. Half of it belongs to
//! each nation, multiplied by that nation's own decree `tariff_multiplier`
//! (Protectionism ×2, Free Trade ×0.5). The duties are taken from the units
//! the buyer receives, rounded down per nation, and go to the national
//! stocks. Trade within one nation pays nothing.
use crate::economy::rate::RATE_SCALE;
use crate::ids::NationId;

/// Duties on the trades of one visiting caravan at a foreign market.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct TariffTerms {
    /// The owner of the market's settlement and its rate in millionths.
    pub market_nation: NationId,
    pub market_rate_millionths: u128,
    /// The owner of the caravan's sender and its rate in millionths.
    pub visitor_nation: NationId,
    pub visitor_rate_millionths: u128,
}

impl TariffTerms {
    /// Units of a trade of `units` owed to the market's nation and to the
    /// visitor's nation, each rounded down; together at most `units`.
    pub fn duties(&self, units: u32) -> (u32, u32) {
        let share = |rate: u128| {
            u32::try_from((u128::from(units) * rate / RATE_SCALE).min(u128::from(units)))
                .expect("at most the traded units")
        };
        let market = share(self.market_rate_millionths);
        let visitor = share(self.visitor_rate_millionths).min(units - market);
        (market, visitor)
    }

    /// The whole duty rate of a trade.
    pub fn total_rate(&self) -> f32 {
        ((self.market_rate_millionths + self.visitor_rate_millionths) as f64 / RATE_SCALE as f64)
            as f32
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn duties_round_down_per_nation_and_never_exceed_the_trade() {
        let terms = TariffTerms {
            market_nation: NationId(0),
            market_rate_millionths: 100_000,
            visitor_nation: NationId(1),
            visitor_rate_millionths: 200_000,
        };
        assert_eq!(terms.duties(100), (10, 20));
        assert_eq!(terms.duties(9), (0, 1));
        assert!((terms.total_rate() - 0.3).abs() < 1e-6);
        let greedy = TariffTerms {
            market_rate_millionths: 800_000,
            visitor_rate_millionths: 800_000,
            ..terms
        };
        assert_eq!(greedy.duties(10), (8, 2));
    }
}
