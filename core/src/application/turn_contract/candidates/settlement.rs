//! Expanded settlement decision domains at the opening of a turn.

use super::{ActionDomains, Parameter};
use crate::application::commands::settlement::contract::OfferSide;
use crate::application::queries::observation::SettlementObservation;
use crate::buildings::passive::BuildingUpgradeRule;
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
    trade_actions(world, observation, &mut actions, false);
    actions
}

pub(super) fn complete_actions(
    world: &World,
    observation: &SettlementObservation,
) -> (ActionDomains, Option<u32>) {
    let mut actions = BTreeMap::from([("clear_market_offers", vec![vec![]])]);
    let mut workers = BTreeMap::<_, Vec<_>>::new();
    let mut recipes = Vec::new();
    let mut upgrades = Vec::new();
    let definitions: BTreeMap<_, _> = observation
        .building_types
        .iter()
        .map(|building| (&building.building_type, building))
        .collect();
    for building in &observation.buildings {
        let id = building.building_id;
        workers.entry(building.max_workers).or_default().push(id);
        if let Some(definition) = definitions.get(&building.building_type) {
            let names: Vec<_> = definition
                .recipes
                .iter()
                .filter_map(|recipe| recipe.id.as_ref())
                .collect();
            if !names.is_empty() {
                recipes.push(vec![
                    Parameter::values("building_id", [id]),
                    Parameter::values("recipe_id", names),
                ]);
            }
        }
        if observation.next_project_id.is_none() {
            continue;
        }
        let targets: Vec<_> = definitions
            .keys()
            .copied()
            .filter(|&target| {
                if target == &building.building_type {
                    return false;
                }
                let definition = world
                    .building_catalog()
                    .get_blueprint(target.as_str())
                    .expect("observed building type");
                let can_upgrade = match &definition.passive_rules().upgrade {
                    BuildingUpgradeRule::Unrestricted => true,
                    BuildingUpgradeRule::ConstructionOnly => false,
                    BuildingUpgradeRule::From(previous) => {
                        previous == building.building_type.as_str()
                    }
                };
                can_upgrade
                    && world
                        .map()
                        .evaluate_building_site(
                            building.position,
                            Some(observation.province_id),
                            definition.site_requirements(),
                        )
                        .is_ok()
            })
            .collect();
        if !targets.is_empty() {
            upgrades.push(vec![
                Parameter::values("building_id", [id]),
                Parameter::values("building_type", targets),
            ]);
        }
    }
    if !workers.is_empty() {
        actions.insert(
            "set_building_workers",
            workers
                .into_iter()
                .map(|(max, ids)| {
                    vec![
                        Parameter::values("building_id", ids),
                        Parameter::range("workers", 0, u64::from(max)),
                    ]
                })
                .collect(),
        );
        actions.insert(
            "demolish",
            vec![vec![Parameter::values(
                "building_id",
                observation
                    .buildings
                    .iter()
                    .map(|building| building.building_id),
            )]],
        );
    }
    if !recipes.is_empty() {
        actions.insert("set_building_recipe", recipes);
    }
    if !upgrades.is_empty() {
        actions.insert("upgrade", upgrades);
    }
    if !observation.projects.is_empty() || observation.next_project_id.is_some() {
        actions.insert(
            "cancel_project",
            vec![vec![Parameter::values(
                "project_id",
                observation
                    .projects
                    .iter()
                    .map(|project| project.project_id)
                    .chain(observation.next_project_id),
            )]],
        );
    }
    let materials = world.resource_catalog().materials();
    if materials.is_empty() {
        actions.insert("set_storage_order", vec![vec![]]);
    } else {
        actions.insert(
            "set_storage_order",
            vec![vec![Parameter::values("resource", materials)]],
        );
    }
    let slots = trade_actions(world, observation, &mut actions, true);
    (actions, slots)
}

fn trade_actions(
    world: &World,
    observation: &SettlementObservation,
    actions: &mut ActionDomains,
    complete: bool,
) -> Option<u32> {
    let materials = world.resource_catalog().materials();
    if materials.is_empty() {
        if complete {
            actions.insert("publish_market_offers", vec![vec![]]);
        }
        return None;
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
    } else if complete {
        actions.insert("publish_market_offers", vec![vec![]]);
    }

    let receivers: Vec<_> = observation
        .trade_partners
        .iter()
        .filter(|partner| complete || partner.trade_allowed)
        .map(|partner| partner.settlement_id)
        .collect();
    if receivers.is_empty() {
        return None;
    }
    let settlement = world
        .settlement(observation.settlement_id)
        .expect("observed settlement is registered");
    let usage =
        settlement.queued_caravan_usage(world.active_caravan_usage(observation.settlement_id));
    let slots = observation
        .trade
        .limits
        .map(|limits| limits.caravan_slots.saturating_sub(usage.slots));
    let cargo = observation.trade.limits.map_or(u32::MAX, |limits| {
        if usage.slots >= limits.caravan_slots {
            0
        } else {
            u64::from(limits.caravan_cargo).saturating_sub(usage.units) as u32
        }
    });
    if cargo == 0 {
        return slots;
    }
    let caravan = |mut offer: Vec<Parameter>| {
        offer.insert(0, Parameter::values("receiver_id", receivers.iter()));
        offer
    };
    if complete {
        // Funding can change in the national phase or after clearing standing offers.
        actions.insert(
            "order_caravan",
            vec![caravan(offer(
                materials.iter(),
                [OfferSide::Buy, OfferSide::Sell],
                cargo,
                0,
            ))],
        );
        return slots;
    }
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
    slots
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
