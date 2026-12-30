//! Caravan transport coordinates the same settlement instances as construction.
use super::World;
use crate::buildings::passive::TradeLimitBonuses;
use crate::economy::ResourceType;
use crate::economy::rate::{RATE_SCALE, change_factor_millionths, rate_millionths};
use crate::ids::NationId;
use crate::ids::SettlementId;
use crate::nation::taxation::MaterialTotals;
use crate::settlement::turn_report::{CaravanDepartureRoute, DispatchedCaravan};
use crate::settlement::{CaravanUsage, TradeCommandError, offer_units};
use crate::trade::caravan::{Caravan, CaravanOutcome, CaravanReturn, CaravanRoute, CaravanState};
use crate::trade::offer::TradeOffer;
use crate::trade::tariff::TariffTerms;
use crate::world::{Point, pathfinding::path_finder::PathFinder};
use std::collections::BTreeMap;
use std::collections::HashMap;

impl World {
    pub fn caravans(&self) -> &[Caravan] {
        self.caravans.caravans()
    }

    pub fn set_base_trade_limits(&mut self, limits: Option<TradeLimitBonuses>) {
        self.base_trade_limits = limits;
        for id in self.settlement_ids() {
            self.settlement_mut(id)
                .expect("registered settlement")
                .set_base_trade_limits(limits);
        }
    }

    /// Sets the tiles a caravan moves per turn before decrees (at least 1).
    pub fn set_caravan_speed(&mut self, speed: usize) {
        self.caravan_speed = speed.max(1);
    }

    /// Tiles the settlement's caravans move this turn: the base speed ×
    /// `(1 + caravan_speed)` of its owner's decrees, rounded down, at least 1.
    pub fn caravan_speed(&self, sender_id: SettlementId) -> usize {
        let factor = change_factor_millionths(self.decree_effects(sender_id).caravan_speed);
        let speed = self.caravan_speed as u128 * factor / RATE_SCALE;
        usize::try_from(speed).unwrap_or(usize::MAX).max(1)
    }

    pub(crate) fn active_caravan_usage(&self, id: SettlementId) -> CaravanUsage {
        let mut usage = CaravanUsage::default();
        for caravan in self
            .caravans()
            .iter()
            .filter(|caravan| caravan.sender_id == id)
        {
            let book = caravan.book();
            let purchased: u64 = book
                .bought_goods()
                .values()
                .map(|&amount| u64::from(amount))
                .sum();
            usage.add(offer_units(book.offers()).saturating_add(purchased));
        }
        usage
    }

    /// Funds a caravan to another registered settlement. Routes are assigned at turn end.
    pub fn order_caravan(
        &mut self,
        sender_id: SettlementId,
        receiver_id: SettlementId,
        offers: HashMap<ResourceType, TradeOffer>,
    ) -> Result<(), TradeCommandError> {
        if self.settlement(sender_id).is_none() {
            return Err(TradeCommandError::UnknownSender(sender_id));
        }
        if self.settlement(receiver_id).is_none() {
            return Err(TradeCommandError::UnknownReceiver(receiver_id));
        }
        if let Some(nation_id) = self.trade_blocked_by(sender_id, receiver_id) {
            return Err(TradeCommandError::TradeBlocked {
                receiver_id,
                nation_id,
            });
        }
        for settlement in [sender_id, receiver_id] {
            if self.is_under_attack(settlement) {
                return Err(TradeCommandError::SettlementUnderAttack(settlement));
            }
        }
        let usage = self.active_caravan_usage(sender_id);
        self.settlement_mut(sender_id)
            .expect("validated caravan sender")
            .order_caravan_with_usage(receiver_id, offers, usage)
    }

    /// Customs duties of trades between a caravan of `sender` and the market
    /// of `market` (§8.3); None within one nation or when trade is blocked.
    pub fn tariff_terms(&self, market: SettlementId, sender: SettlementId) -> Option<TariffTerms> {
        let market_nation = self.settlement_owner(market)?;
        let visitor_nation = self.settlement_owner(sender)?;
        if market_nation == visitor_nation {
            return None;
        }
        let total = self
            .diplomacy
            .rules()
            .tariff(self.diplomacy.relation(market_nation, visitor_nation))?;
        let half = |nation| {
            let multiplier = self
                .nation_decree_effects(nation)
                .map_or(1.0, |effects| effects.tariff_multiplier);
            rate_millionths((total * 0.5 * multiplier).max(0.0))
        };
        Some(TariffTerms {
            market_nation,
            market_rate_millionths: half(market_nation),
            visitor_nation,
            visitor_rate_millionths: half(visitor_nation),
        })
    }

    /// The whole duty rate a trade between the two settlements pays (0.0
    /// within one nation or when trade is blocked).
    pub fn tariff_rate(&self, a: SettlementId, b: SettlementId) -> f32 {
        self.tariff_terms(a, b)
            .map_or(0.0, |terms| terms.total_rate())
    }

    /// Stores the customs duties of one market in the national stocks, up to
    /// their capacity; per nation the duties received and lost.
    pub(crate) fn collect_duties(
        &mut self,
        duties: &BTreeMap<NationId, MaterialTotals>,
    ) -> BTreeMap<NationId, (MaterialTotals, MaterialTotals)> {
        let mut collected = BTreeMap::new();
        for (&nation_id, materials) in duties {
            let Ok(nation) = self.nation_mut(nation_id) else {
                continue;
            };
            let (received, lost): &mut (MaterialTotals, MaterialTotals) =
                collected.entry(nation_id).or_default();
            for (resource, &amount) in materials {
                let offered = u32::try_from(amount).unwrap_or(u32::MAX);
                let accepted =
                    u64::from(nation.deposit_resource(resource.clone(), offered).accepted);
                if accepted > 0 {
                    *received.entry(resource.clone()).or_default() += accepted;
                }
                if amount > accepted {
                    *lost.entry(resource.clone()).or_default() += amount - accepted;
                }
            }
        }
        collected
    }

    pub(crate) fn prepare_settlement_turn(
        &mut self,
        id: SettlementId,
        finder: &mut PathFinder,
        turn: u64,
    ) -> crate::settlement::PreparedTurn {
        let province_id = self
            .settlement_province(id)
            .expect("registered settlement province");
        let tariffs: HashMap<SettlementId, TariffTerms> = self
            .caravans()
            .iter()
            .filter(|caravan| caravan.state() == CaravanState::Trading && caravan.receiver_id == id)
            .filter_map(|caravan| {
                Some((caravan.sender_id, self.tariff_terms(id, caravan.sender_id)?))
            })
            .collect();
        let mut visitors: Vec<_> = self
            .caravans
            .caravans_mut()
            .iter_mut()
            .filter(|caravan| caravan.state() == CaravanState::Trading && caravan.receiver_id == id)
            .collect();
        visitors.sort_by_key(|caravan| caravan.sender_id);
        self.settlements
            .get_mut(id)
            .expect("registered settlement")
            .prepare_turn(
                &mut crate::world::settlement_environment::MapSettlementEnvironment::new(
                    &self.map,
                    finder,
                    &mut self.territory,
                )
                .with_province(province_id),
                &mut visitors,
                turn,
                province_id,
                &tariffs,
            )
    }

    pub(crate) fn capital_trade_locations(&self) -> HashMap<SettlementId, Point> {
        self.settlements()
            .map(|settlement| {
                let capital = settlement
                    .capital()
                    .expect("registered settlement has a capital");
                (
                    settlement.id(),
                    Point(capital.x as usize, capital.y as usize),
                )
            })
            .collect()
    }
    pub(crate) fn begin_trade_turn(&mut self) {
        let speeds: HashMap<SettlementId, usize> = self
            .caravans()
            .iter()
            .map(|caravan| (caravan.sender_id, self.caravan_speed(caravan.sender_id)))
            .collect();
        self.caravans
            .advance(|sender| speeds.get(&sender).copied().unwrap_or(self.caravan_speed));
        for caravan in self.caravans.take_returned() {
            if let Ok(sender) = self.settlement_mut(caravan.sender_id) {
                sender.receive_caravan(caravan.try_into_return().expect("caravan back home"));
            }
        }
        let existing: std::collections::HashSet<_> = self.settlement_ids().into_iter().collect();
        // Decided before borrowing the caravans mutably: a war or embargo
        // declared since departure stops the trade at the receiver (§8.1).
        let blocked: Vec<bool> = self
            .caravans()
            .iter()
            .map(|caravan| !self.trade_allowed(caravan.sender_id, caravan.receiver_id))
            .collect();
        for (caravan, blocked) in self.caravans.caravans_mut().iter_mut().zip(blocked) {
            if caravan.state() != CaravanState::Trading {
                continue;
            }
            if !existing.contains(&caravan.receiver_id) {
                caravan.abort_trading(CaravanOutcome::ReceiverMissing);
            } else if blocked {
                caravan.abort_trading(CaravanOutcome::TradeBlocked);
            }
        }
    }

    pub(crate) fn finish_trade_turn(
        &mut self,
        locations: &HashMap<SettlementId, Point>,
        finder: &mut PathFinder,
    ) -> HashMap<SettlementId, Vec<DispatchedCaravan>> {
        let mut routed = HashMap::new();
        for id in self.settlement_ids() {
            let departures = self
                .settlement_mut(id)
                .expect("registered settlement")
                .take_dispatched_caravans();
            for cargo in departures {
                let mut departure = DispatchedCaravan::from_cargo(&cargo);
                let route = locations
                    .get(&cargo.sender_id)
                    .zip(locations.get(&cargo.receiver_id));
                let (status, returned) = if self.settlement(cargo.receiver_id).is_none() {
                    (
                        CaravanDepartureRoute::ReceiverMissing,
                        Some(CaravanReturn::undelivered(
                            cargo,
                            CaravanOutcome::ReceiverMissing,
                        )),
                    )
                } else if !self.trade_allowed(cargo.sender_id, cargo.receiver_id) {
                    // Ordered before a war or embargo of this turn: it never leaves.
                    (
                        CaravanDepartureRoute::TradeBlocked,
                        Some(CaravanReturn::undelivered(
                            cargo,
                            CaravanOutcome::TradeBlocked,
                        )),
                    )
                } else if let Some(route) = route.and_then(|(&start, &end)| {
                    let path = self.path_between(finder, start, end)?;
                    CaravanRoute::from_points(start, end, path)
                }) {
                    self.caravans.add(Caravan::from_cargo_route(cargo, route));
                    (CaravanDepartureRoute::Routed, None)
                } else {
                    (
                        CaravanDepartureRoute::NoRoute,
                        Some(CaravanReturn::undelivered(cargo, CaravanOutcome::NoRoute)),
                    )
                };
                departure.route = Some(status);
                routed.entry(id).or_insert_with(Vec::new).push(departure);
                if let Some(returned) = returned {
                    self.settlement_mut(id)
                        .expect("registered sender")
                        .receive_caravan(returned);
                }
            }
        }
        routed
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::settlement::Settlement;
    use crate::test_support::material;
    use crate::world::{Map, Position, Province, terrain::area::Area};
    use std::sync::Arc;

    #[test]
    fn world_order_checks_pending_and_live_caravans_against_capacity() {
        let mut world = World::new(
            Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![1, 2]),
            vec![Province::new(1), Province::new(2)],
        );
        world.set_base_trade_limits(Some(TradeLimitBonuses {
            caravan_slots: 1,
            caravan_cargo: 10,
            ..TradeLimitBonuses::default()
        }));
        let sender = SettlementId(1);
        let receiver = SettlementId(2);
        let mut settlement = Settlement::new(sender, 10, 0, Arc::default());
        let wood = material("wood");
        settlement.deposit(wood.clone(), 2);
        world
            .add_settlement_at(1, Position { x: 0, y: 0 }, settlement)
            .unwrap();
        world
            .add_settlement_at(
                2,
                Position { x: 1, y: 0 },
                Settlement::new(receiver, 10, 0, Arc::default()),
            )
            .unwrap();
        let offers = || HashMap::from([(wood.clone(), TradeOffer::sell(1, 1))]);
        world.order_caravan(sender, receiver, offers()).unwrap();
        assert_eq!(
            world.order_caravan(sender, receiver, offers()),
            Err(TradeCommandError::CaravanCapacityExceeded)
        );

        let mut finder = PathFinder::new(2, 1);
        world
            .process_settlement_turn_for_test(sender, &mut finder)
            .unwrap();
        let locations = world.capital_trade_locations();
        let departures = world.finish_trade_turn(&locations, &mut finder);
        assert_eq!(departures[&sender].len(), 1);
        assert_eq!(
            departures[&sender][0].route,
            Some(CaravanDepartureRoute::Routed)
        );
        assert_eq!(
            world.order_caravan(sender, receiver, offers()),
            Err(TradeCommandError::CaravanCapacityExceeded)
        );
        assert_eq!(
            world.settlement(sender).unwrap().inventory().amount(wood),
            1
        );
    }
}
