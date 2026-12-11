//! Expanded settlement decision domains at the opening of a turn.

use super::{ActionDomains, Parameter};
use crate::application::commands::settlement::contract::OfferSide;
use crate::application::queries::observation::SettlementObservation;
use crate::economy::ResourceType;
use crate::world::World;
use std::collections::BTreeMap;

const PRODUCTIVITY_PERCENTS: [u8; 6] = [0, 20, 40, 60, 80, 100];
const MAX_QUOTE_VALUE: u64 = u32::MAX as u64;

pub(super) fn actions(world: &World, observation: &SettlementObservation) -> ActionDomains {
    let mut actions = BTreeMap::from([("clear_market_offers", vec![vec![]])]);
    if !observation.buildings.is_empty() {
        actions.insert(
            "set_building_workers",
            vec![vec![
                Parameter::values(
                    "building_id",
                    observation
                        .buildings
                        .iter()
                        .map(|building| building.building_id),
                ),
                Parameter::values("productivity_percent", PRODUCTIVITY_PERCENTS),
            ]],
        );
    }

    let materials = world.resource_catalog().materials();
    if materials.is_empty() {
        return actions;
    }
    let market_units = observation.trade.limits.map_or(u32::MAX, |limits| {
        if limits.offer_slots == 0 {
            0
        } else {
            limits.open_offer_units
        }
    });
    if market_units > 0 {
        // Standing quotes can be published before the goods or gold arrive.
        actions.insert(
            "publish_market_offers",
            vec![offer(
                materials.iter(),
                [OfferSide::Buy, OfferSide::Sell],
                market_units,
                0,
            )],
        );
    }

    let receivers: Vec<_> = observation
        .trade_partners
        .iter()
        .filter(|partner| partner.trade_allowed)
        .map(|partner| partner.settlement_id)
        .collect();
    if receivers.is_empty() {
        return actions;
    }
    let settlement = world
        .settlement(observation.settlement_id)
        .expect("observed settlement is registered");
    let usage =
        settlement.queued_caravan_usage(world.active_caravan_usage(observation.settlement_id));
    let cargo = observation.trade.limits.map_or(u32::MAX, |limits| {
        if usage.slots >= limits.caravan_slots {
            0
        } else {
            u64::from(limits.caravan_cargo).saturating_sub(usage.units) as u32
        }
    });
    if cargo == 0 {
        return actions;
    }
    let caravan = |mut offer: Vec<Parameter>| {
        offer.insert(0, Parameter::values("receiver_id", receivers.iter()));
        offer
    };
    // National subsidies execute first, so opening gold cannot bound a buy.
    // A single zero-price buy carries nothing and would always be rejected.
    let mut rows = vec![caravan(offer(materials.iter(), [OfferSide::Buy], cargo, 1))];
    let (reserved, _) = settlement.caravan_market_reservations();
    let mut sell_by_capacity: BTreeMap<u32, Vec<&ResourceType>> = BTreeMap::new();
    for resource in materials {
        let stock = observation
            .inventory
            .stored
            .get(resource)
            .copied()
            .unwrap_or(0)
            .saturating_sub(reserved.get(resource).copied().unwrap_or(0));
        if stock > 0 {
            sell_by_capacity
                .entry(stock.min(cargo))
                .or_default()
                .push(resource);
        }
    }
    rows.extend(
        sell_by_capacity
            .into_iter()
            .map(|(units, resources)| caravan(offer(resources, [OfferSide::Sell], units, 0))),
    );
    actions.insert("order_caravan", rows);
    actions
}

fn offer<'a>(
    resources: impl IntoIterator<Item = &'a ResourceType>,
    sides: impl IntoIterator<Item = OfferSide>,
    max_units: u32,
    min_price: u64,
) -> Vec<Parameter> {
    vec![
        Parameter::values("resource", resources),
        Parameter::values("side", sides),
        Parameter::range("units", 1, u64::from(max_units)),
        Parameter::range("price_per_unit", min_price, MAX_QUOTE_VALUE),
    ]
}
