use crate::domain::buildings::passive::TradeLimitBonuses;
use crate::domain::economy::ResourceType;
use crate::domain::settlement::TradeCommandError;
use crate::domain::trade::offer::TradeOffer;
use std::collections::HashMap;

/// Persistent market templates. Earlier published entries have higher capacity priority.
#[derive(Debug, Default)]
pub(in crate::domain::settlement) struct MarketOffers {
    offers: HashMap<ResourceType, TradeOffer>,
    priority: Vec<ResourceType>,
}

impl MarketOffers {
    pub fn new(entries: Vec<(ResourceType, TradeOffer)>) -> Result<Self, TradeCommandError> {
        let mut result = Self::default();
        for (resource, offer) in entries {
            if result.offers.contains_key(&resource) {
                return Err(TradeCommandError::DuplicateOffer(resource));
            }
            result.priority.push(resource.clone());
            result.offers.insert(resource, offer);
        }
        Ok(result)
    }

    pub fn as_map(&self) -> &HashMap<ResourceType, TradeOffer> {
        &self.offers
    }

    pub fn iter(&self) -> impl Iterator<Item = (&ResourceType, &TradeOffer)> {
        self.priority
            .iter()
            .map(|resource| (resource, &self.offers[resource]))
    }

    pub fn fits(&self, limits: Option<TradeLimitBonuses>) -> bool {
        limits.is_none_or(|limits| {
            self.offers.len() <= limits.offer_slots as usize
                && self
                    .offers
                    .values()
                    .map(|offer| u64::from(offer.remaining_units()))
                    .sum::<u64>()
                    <= u64::from(limits.open_offer_units)
        })
    }

    pub fn reset_progress(&mut self) {
        for offer in self.offers.values_mut() {
            *offer = offer.clone().without_progress();
        }
    }

    pub fn fundable(&self, limits: Option<TradeLimitBonuses>) -> HashMap<ResourceType, TradeOffer> {
        let Some(limits) = limits else {
            return self.offers.clone();
        };
        let mut remaining = limits.open_offer_units;
        self.iter()
            .filter_map(|(resource, offer)| {
                let units = offer.remaining_units().min(remaining);
                if units == 0 {
                    return None;
                }
                remaining -= units;
                Some((resource.clone(), offer.clone().take_share(units)))
            })
            .take(limits.offer_slots as usize)
            .collect()
    }
}
