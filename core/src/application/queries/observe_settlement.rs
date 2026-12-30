//! Builds a settlement's observation from the authoritative world.
//! Only the observed settlement, its own province tiles, the public catalog and
//! the IDs of other settlements are read.
use crate::application::commands::settlement::contract::{OfferSide, OfferSpec};
use crate::application::queries::observation::{
    BuildingObservation, BuildingTypeObservation, InventoryObservation, LastTurnObservation,
    NationPolicyObservation, ProjectObservation, ProjectTarget, RecipeObservation, ResourceAmounts,
    SettlementObservation, StatModifierObservation, TileObservation, TileState, TradeObservation,
    TradePartner, WorkforceObservation,
};
use crate::application::queries::observation::{KnownMarketObservation, KnownMarketOffer};
use crate::application::queries::troop_observation::troop_observations;
use crate::buildings::Building;
use crate::buildings::definition::BuildingBehavior;
use crate::economy::{ResourceInventory, ResourceType};
use crate::ids::{BuildingTypeId, SettlementId};
use crate::intelligence::{Information, InformationSnapshot, MarketOfferSide};
use crate::nation::diplomacy::Relation;
use crate::settlement::Settlement;
use crate::settlement::projects::ProjectResult;
use crate::settlement::turn_report::TurnReport;
use crate::spatial::TileOccupancy;
use crate::trade::offer::TradeOffer;
use crate::world::{World, WorldError};

pub(crate) fn observe_settlement(
    world: &World,
    settlement_id: SettlementId,
    turn: u64,
    last_turn: Option<&TurnReport>,
    economic_context: bool,
) -> Result<SettlementObservation, WorldError> {
    ObservationQuery {
        world,
        economic_context,
    }
    .observe(settlement_id, turn, last_turn)
}

struct ObservationQuery<'a> {
    economic_context: bool,
    world: &'a World,
}

impl ObservationQuery<'_> {
    /// `turn` is the number of completed global turns and `last_turn` the
    /// settlement's report from the latest one, both kept by the coordinator.
    fn observe(
        &self,
        settlement_id: SettlementId,
        turn: u64,
        last_turn: Option<&TurnReport>,
    ) -> Result<SettlementObservation, WorldError> {
        let settlement = self
            .world
            .settlement(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        let province_id = self
            .world
            .settlement_province(settlement_id)
            .ok_or(WorldError::MissingSettlement(settlement_id))?;
        let mut buildings: Vec<_> = settlement.buildings().map(building_observation).collect();
        buildings.sort_by_key(|building| building.building_id);
        Ok(SettlementObservation {
            economic_forecast: if self.economic_context {
                Some(
                    super::forecast::forecast(self.world, settlement_id, &[], &[])?
                        .economic_forecast,
                )
            } else {
                None
            },
            turn,
            settlement_id,
            province_id,
            population: settlement.population(),
            happiness: self
                .world
                .settlement_happiness(settlement_id)?
                .map(|happiness| happiness.score()),
            gold: settlement.gold(),
            passive_building_effects: settlement.passive_building_effects(),
            inventory: InventoryObservation {
                capacity: settlement.inventory().capacity(),
                stored: materials(settlement.inventory()),
                stored_total: settlement.inventory().total_amount(),
                pending: materials(settlement.pending_inventory()),
                storage_order: settlement.storage_order().to_vec(),
            },
            workforce: WorkforceObservation {
                available: settlement.population(),
                requested: buildings
                    .iter()
                    .map(|building| u64::from(building.requested_workers))
                    .sum(),
                employed: buildings
                    .iter()
                    .map(|building| u64::from(building.current_workers))
                    .sum(),
            },
            needs_per_turn: settlement
                .needs_per_turn_under(self.world.food_ration(settlement_id).as_ref())
                .into_iter()
                .collect(),
            buildings,
            projects: projects(settlement),
            next_project_id: settlement.next_project_id(),
            trade: TradeObservation {
                limits: settlement.trade_limits(),
                market_offers: market_offers(settlement),
                known_markets: settlement
                    .known_markets()
                    .filter_map(known_market)
                    .collect(),
                caravans_in_transit: self
                    .world
                    .caravans()
                    .iter()
                    .filter(|caravan| caravan.sender_id == settlement_id)
                    .count(),
                caravans_returning: settlement.returning_caravans().len(),
            },
            last_turn: last_turn.map(last_turn_observation),
            territory: self.own_tiles(settlement_id)?,
            trade_partners: self.trade_partners(settlement_id),
            building_types: self.building_types(settlement_id),
            nation: self
                .nation_policy(settlement_id)
                .ok_or(WorldError::MissingSettlement(settlement_id))?,
            troops: troop_observations(
                self.world,
                self.world.settlement_owner(settlement_id),
                settlement.known_troops(),
            ),
        })
    }

    /// The owner's policy: a settlement sees its nation's policy and adapts to
    /// it (§5.3). None only for an unknown settlement.
    fn nation_policy(&self, settlement_id: SettlementId) -> Option<NationPolicyObservation> {
        let nation = self
            .world
            .nation(self.world.settlement_owner(settlement_id)?)?;
        Some(NationPolicyObservation {
            nation_id: nation.id(),
            tax_rate: nation.tax_rate(),
            capital: nation.capital(),
            is_capital: nation.capital() == settlement_id,
            active_decrees: nation.decrees().active().cloned().collect(),
            at_war_with: self
                .world
                .nations()
                .iter()
                .map(|other| other.id())
                .filter(|&other| {
                    other != nation.id()
                        && matches!(
                            self.world.diplomacy().relation(nation.id(), other),
                            Relation::War { .. }
                        )
                })
                .collect(),
        })
    }

    fn own_tiles(&self, settlement_id: SettlementId) -> Result<Vec<TileObservation>, WorldError> {
        let map = self.world.map();
        let calculator = self
            .world
            .settlement(settlement_id)
            .filter(|_| self.economic_context)
            .and_then(Settlement::building_productivity_calculator);
        let mut routes = calculator.map(|c| {
            (
                c,
                crate::world::pathfinding::path_finder::PathFinder::new(map.width, map.height),
            )
        });
        Ok(self
            .world
            .controlled_positions(settlement_id)?
            .into_iter()
            .filter_map(|position| {
                let area = &self.world.map().terrain[self.world.map().tile_index(position)?];
                let occupancy = match self.world.territory().tile_at(position).occupancy() {
                    TileOccupancy::Empty => TileState::Empty,
                    TileOccupancy::Building(reference)
                        if reference.settlement_id == settlement_id =>
                    {
                        TileState::OwnBuilding {
                            building_id: reference.building_id,
                        }
                    }
                    TileOccupancy::Construction(reference)
                        if reference.settlement_id == settlement_id =>
                    {
                        TileState::OwnConstruction {
                            project_id: reference.project_id,
                        }
                    }
                    TileOccupancy::Building(_) | TileOccupancy::Construction(_) => {
                        TileState::Foreign
                    }
                };
                let travel_cost = routes.as_mut().and_then(|(c, finder)| {
                    c.travel_cost_to(
                        position,
                        &mut crate::world::settlement_environment::AStarTravelCosts::new(
                            map, finder,
                        ),
                    )
                });
                let access_efficiency = self.economic_context.then(|| {
                    calculator.map_or(1.0, |c| c.policy().productivity(travel_cost).as_factor())
                });
                Some(TileObservation {
                    travel_cost,
                    access_efficiency,
                    position,
                    elevation: area.determine_elevation(),
                    moisture: area.determine_moisture(),
                    coastal: self.world.map().is_coastal(position),
                    deposit: self.world.map().deposit_at(position),
                    occupancy,
                    buildable: self
                        .world
                        .validate_construction_site(settlement_id, position)
                        .is_ok(),
                })
            })
            .collect())
    }

    fn trade_partners(&self, settlement_id: SettlementId) -> Vec<TradePartner> {
        self.world
            .settlements()
            .filter(|settlement| settlement.id() != settlement_id)
            .filter_map(|settlement| {
                let id = settlement.id();
                Some(TradePartner {
                    settlement_id: id,
                    province_id: self.world.settlement_province(id)?,
                    nation_id: self.world.settlement_owner(id)?,
                    trade_allowed: self.world.trade_allowed(settlement_id, id),
                    tariff_rate: self.world.tariff_rate(settlement_id, id),
                })
            })
            .collect()
    }

    fn building_types(&self, settlement_id: SettlementId) -> Vec<BuildingTypeObservation> {
        self.world
            .building_catalog()
            .ids()
            .into_iter()
            .filter_map(|id| self.world.building_catalog().get_blueprint(id))
            .map(|definition| {
                let cost = self
                    .world
                    .effective_construction_cost(settlement_id, &definition);
                (definition, cost)
            })
            .map(|(definition, cost)| BuildingTypeObservation {
                building_type: BuildingTypeId::new(definition.id()),
                name: definition.name().to_owned(),
                tier: definition.tier(),
                max_workers: definition.max_workers(),
                construction_resources: positive(cost.needed_resources.iter()),
                construction_turns: cost.turn_cost,
                required_deposit: definition.required_deposit(),
                requires_coast: definition.requires_coast(),
                requires_province_deposit: definition.requires_province_deposit(),
                biome_efficiencies: definition.biome_efficiencies().cloned(),
                passive_rules: (definition.passive_rules() != &Default::default())
                    .then(|| definition.passive_rules().clone()),
                recipes: definition
                    .recipes()
                    .iter()
                    .map(|recipe| RecipeObservation {
                        id: Some(recipe.id.clone()),
                        inputs: recipe.inputs.iter().cloned().collect(),
                        outputs: recipe.outputs.iter().cloned().collect(),
                    })
                    .collect(),
                stat_modifiers: definition
                    .behaviors()
                    .iter()
                    .filter_map(|behavior| match behavior {
                        BuildingBehavior::StatModifier {
                            stat,
                            base_amount,
                            per_worker_amount,
                        } => Some(StatModifierObservation {
                            stat: *stat,
                            base_amount: *base_amount,
                            per_worker_amount: *per_worker_amount,
                        }),
                        BuildingBehavior::Production { .. } => None,
                    })
                    .collect(),
            })
            .collect()
    }
}

fn materials(inventory: &ResourceInventory) -> ResourceAmounts {
    positive(
        inventory
            .resources()
            .iter()
            .filter(|(resource, _)| **resource != ResourceType::Labour),
    )
}

fn positive<'a>(amounts: impl Iterator<Item = (&'a ResourceType, &'a u32)>) -> ResourceAmounts {
    amounts
        .filter(|(_, amount)| **amount > 0)
        .map(|(resource, &amount)| (resource.clone(), amount))
        .collect()
}

fn building_observation(building: &Building) -> BuildingObservation {
    let max_workers = building.definition().max_workers();
    BuildingObservation {
        building_id: building.instance_id(),
        building_type: BuildingTypeId::new(building.definition().id()),
        position: building.position(),
        active: building.is_active(),
        max_workers,
        requested_workers: building.requested_workers(),
        current_workers: building.current_workers(),
        selected_recipe_id: building.selected_recipe_id().map(str::to_owned),
        location_productivity: building.location_productivity(),
    }
}

fn projects(settlement: &Settlement) -> Vec<ProjectObservation> {
    settlement
        .active_projects()
        .iter()
        .map(|project| ProjectObservation {
            project_id: project.id(),
            target: match project.result() {
                ProjectResult::ConstructBuilding {
                    position,
                    definition,
                } => ProjectTarget::Construct {
                    building_type: BuildingTypeId::new(definition.id()),
                    position: *position,
                },
                ProjectResult::UpgradeBuilding {
                    target_instance_id,
                    new_definition,
                } => ProjectTarget::Upgrade {
                    building_id: *target_instance_id,
                    building_type: BuildingTypeId::new(new_definition.id()),
                },
                ProjectResult::RecruitUnit { .. } => ProjectTarget::Other,
            },
            remaining_resources: positive(project.remaining_cost().needed_resources.iter()),
            remaining_turns: project.remaining_cost().turn_cost,
        })
        .collect()
}

fn market_offers(settlement: &Settlement) -> Vec<OfferSpec> {
    settlement
        .market_offers_in_priority_order()
        .map(|(resource, offer)| match offer {
            TradeOffer::Sell(sell) => OfferSpec {
                resource: resource.clone(),
                side: OfferSide::Sell,
                units: sell.get_amount_to_sell(),
                price_per_unit: sell.get_minimal_price_per_unit(),
            },
            TradeOffer::Buy(buy) => OfferSpec {
                resource: resource.clone(),
                side: OfferSide::Buy,
                units: buy.get_remaining_amount_to_buy(),
                price_per_unit: buy.get_maximum_price_per_unit(),
            },
        })
        .collect()
}

fn known_market(snapshot: &InformationSnapshot) -> Option<KnownMarketObservation> {
    match snapshot.information() {
        Information::ForeignMarket {
            market,
            province_id,
            offers,
        } => Some(KnownMarketObservation {
            market: *market,
            province_id: *province_id,
            observed_turn: snapshot.observed_turn(),
            offers: offers
                .iter()
                .map(|(resource, offer)| {
                    let side = match offer.side {
                        MarketOfferSide::Buy => OfferSide::Buy,
                        MarketOfferSide::Sell => OfferSide::Sell,
                    };
                    (
                        resource.clone(),
                        KnownMarketOffer {
                            side,
                            units: offer.units,
                            unit_price_limit: offer.unit_price_limit,
                        },
                    )
                })
                .collect(),
        }),
        Information::TroopPresence { .. } => None,
    }
}

fn last_turn_observation(report: &TurnReport) -> LastTurnObservation {
    let mut lost = std::collections::BTreeMap::new();
    for loss in &report.inventory.losses {
        *lost.entry(loss.resource.clone()).or_default() += loss.amount;
    }
    let mut market_trade_units = std::collections::BTreeMap::new();
    for trade in &report.trade.market_trades {
        *market_trade_units
            .entry(trade.execution.resource.clone())
            .or_default() += u64::from(trade.execution.units);
    }
    let ids = |completed: bool| {
        report
            .projects
            .iter()
            .filter(|outcome| outcome.result.is_ok() == completed)
            .map(|outcome| outcome.project_id)
            .collect()
    };
    LastTurnObservation {
        satisfaction_percent: report.consumption.satisfaction_percent,
        happiness: report.happiness.clone(),
        missing_needs: report.consumption.missing_resources.clone(),
        produced: report.inventory.produced.clone(),
        population_consumed: report.inventory.population_consumed.clone(),
        project_consumed: report.inventory.project_consumed.clone(),
        production_consumed: report.inventory.production_consumed.clone(),
        lost,
        trade_reserved: report.inventory.trade_reserved.clone(),
        trade_received: report.inventory.trade_received.clone(),
        gold_received: report.trade.gold_received,
        market_trades: report.trade.market_trades.len(),
        market_trade_units,
        caravans_dispatched: report.trade.caravans_dispatched.len(),
        unfunded_caravan_orders: report.trade.unfunded_caravan_orders.len(),
        completed_projects: ids(true),
        failed_projects: ids(false),
        production_tax: report.inventory.taxed.clone(),
    }
}
