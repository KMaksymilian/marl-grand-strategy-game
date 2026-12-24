//! Executes the phases of one global turn.
use std::collections::BTreeMap;

use super::{
    NationDecision, PhaseExecution, SettlementDecision, SimulationError, SimulationTurnReport,
    TurnPhase,
};
use crate::application::commands::nation::handler::handle_nation_decision;
use crate::application::commands::settlement::{CommandDispatch, handler::handle_decision};
use crate::ids::{NationId, SettlementId};
use crate::military::MilitaryTurnReport;
use crate::nation::report::NationTurnReport;
use crate::nation::taxation::{MaterialTotals, NationTaxReport};
use crate::world::{World, pathfinding::path_finder::PathFinder};

/// Completes each phase for every settlement in ascending ID order.
/// Preflight errors preserve the world and the decision queue.
pub(super) fn run_turn(
    world: &mut World,
    finder: &mut PathFinder,
    pending_decisions: &mut BTreeMap<SettlementId, Vec<SettlementDecision>>,
    pending_nation_decisions: &mut BTreeMap<NationId, Vec<NationDecision>>,
    current_turn: u64,
    nation_batch: Vec<NationDecision>,
    settlement_batch: Vec<SettlementDecision>,
) -> Result<SimulationTurnReport, SimulationError> {
    let turn = current_turn
        .checked_add(1)
        .ok_or(SimulationError::TurnOverflow)?;
    let ids: Vec<_> = world
        .settlements()
        .map(|settlement| settlement.id())
        .collect();
    for &id in &ids {
        world
            .validate_settlement_turn(id)
            .map_err(|error| SimulationError::World {
                settlement_id: id,
                error,
            })?;
    }

    // National actions execute before settlement actions, making policy changes
    // and subsidies available during their resolution. Iterate in ascending ID
    // order, with previously queued decisions first for each actor.
    let mut pending = std::mem::take(pending_nation_decisions);
    for decision in nation_batch {
        pending
            .entry(decision.nation_id)
            .or_default()
            .push(decision);
    }
    let mut nation_decisions = Vec::new();
    for (_, queued) in pending {
        for decision in queued {
            nation_decisions.push(
                handle_nation_decision(world, &decision)
                    .expect("queued decisions belong to registered nations"),
            );
        }
    }

    // Upkeep of active decrees, right after the decisions (a decree revoked
    // above pays nothing). A decree that cannot be paid is revoked (cooldown)
    // and has no effect this turn.
    let mut upkeep = world.pay_decree_upkeep();
    // Armies are fed and paid next, from what the decisions and the decrees
    // left in the national stock and treasury (§10.3).
    let mut army_upkeep = world.pay_army_upkeep();
    // War (§11): withdrawals, marches, battles and conquests, then the sieges,
    // so settlements under attack pay no tax and do not trade this turn.
    let soldiers = world.nation_soldiers();
    let mut war = world.resolve_war();

    let mut execution = Vec::new();
    let mut decisions = Vec::new();
    let mut pending = std::mem::take(pending_decisions);
    for decision in settlement_batch {
        pending
            .entry(decision.settlement_id)
            .or_default()
            .push(decision);
    }
    for &id in &ids {
        execution.push(PhaseExecution {
            phase: TurnPhase::Decisions,
            settlement_id: id,
        });
        for decision in pending.remove(&id).unwrap_or_default() {
            decisions.push(
                handle_decision(CommandDispatch::new(world), &decision)
                    .expect("queued decisions belong to registered settlements"),
            );
        }
    }

    world.begin_trade_turn();
    let mut prepared = Vec::with_capacity(ids.len());
    // Customs duties of the market trades (§8.3), stored in the national
    // stocks before the taxes of this turn.
    let mut taxes: BTreeMap<NationId, NationTaxReport> = BTreeMap::new();
    for &id in &ids {
        execution.push(PhaseExecution {
            phase: TurnPhase::Preparation,
            settlement_id: id,
        });
        let state = world.prepare_settlement_turn(id, finder, turn);
        for (nation_id, (received, lost)) in world.collect_duties(state.duties()) {
            let nation = taxes.entry(nation_id).or_default();
            add_totals(&mut nation.tariffs_received, &received);
            add_totals(&mut nation.tariffs_lost, &lost);
        }
        prepared.push((id, state));
    }

    let mut allocated = Vec::with_capacity(prepared.len());
    for (id, state) in prepared {
        execution.push(PhaseExecution {
            phase: TurnPhase::Allocation,
            settlement_id: id,
        });
        allocated.push((id, world.allocate_settlement_turn(id, state)));
    }

    let mut consumed = Vec::with_capacity(allocated.len());
    for (id, state) in allocated {
        execution.push(PhaseExecution {
            phase: TurnPhase::Consumption,
            settlement_id: id,
        });
        consumed.push((id, world.consume_settlement_turn(id, state)));
    }

    for (id, state) in &consumed {
        let id = *id;
        execution.push(PhaseExecution {
            phase: TurnPhase::Construction,
            settlement_id: id,
        });
        world.progress_settlement_construction(id, state);
    }

    let mut produced = Vec::with_capacity(consumed.len());
    for (id, state) in consumed {
        execution.push(PhaseExecution {
            phase: TurnPhase::Production,
            settlement_id: id,
        });
        produced.push((id, world.produce_settlement_turn(id, state)));
    }

    // Taxation: the owner's rate × this turn's gross output of every
    // settlement, before storage. Settlements of one nation fill its stock in
    // ascending ID, which decides who meets a full capacity.
    let mut taxed = Vec::with_capacity(produced.len());
    for (id, mut state) in produced {
        execution.push(PhaseExecution {
            phase: TurnPhase::Taxation,
            settlement_id: id,
        });
        let collection = world
            .collect_taxes(id, &mut state)
            .expect("every registered settlement has an owner");
        taxed.push((id, state, collection));
    }

    let mut settlements = BTreeMap::new();
    for (id, state, mut collection) in taxed {
        execution.push(PhaseExecution {
            phase: TurnPhase::EconomicUpdates,
            settlement_id: id,
        });
        let mut report = world
            .finish_settlement_turn(id, state, collection.report.effective_rate, finder)
            .expect("registered settlement");
        let gold_tax = report
            .happiness
            .as_ref()
            .map_or(0, |income| income.gold_tax);
        let nation_id = collection.report.nation_id;
        let gold_received = world
            .collect_gold_tax(nation_id, gold_tax)
            .expect("every registered settlement has an owner");

        collection.report.gold_tax = gold_tax;
        report.taxation = Some(collection.report.clone());
        let nation = taxes.entry(nation_id).or_default();
        add_totals(&mut nation.stock_received, &collection.stock_received);
        add_totals(&mut nation.stock_lost, &collection.stock_lost);
        nation.gold_received += gold_received;
        nation.gold_lost += u128::from(gold_tax - gold_received);
        nation.settlements.insert(id, collection.report);
        settlements.insert(id, report);
    }
    let locations = world.capital_trade_locations();
    for (sender, departures) in world.finish_trade_turn(&locations, finder) {
        settlements
            .get_mut(&sender)
            .expect("every caravan sender has a report")
            .trade
            .caravans_dispatched = departures;
    }
    // National timers count completed turns, so they tick once, after every
    // phase; the nation reports show the state at the end of the turn.
    // Recruitments count down; finished units join their armies, ready to
    // act from the next turn.
    let mut recruits = world.finish_recruitments();
    world.refill_garrisons();
    // Troop observations (MGS-45) at the final positions of the turn.
    world.observe_troops();
    // War weariness (§8.5): this turn's wars, battles and fallen.
    let mut weariness = world.update_war_weariness(&war.battles, &soldiers);
    world.advance_nations_turn();
    // Diplomatic events of this turn: from decisions and from the end of the
    // turn (expired proposals, ended truces), per recipient.
    let mut events: BTreeMap<NationId, Vec<_>> = BTreeMap::new();
    for (nation_id, event) in world.take_diplomatic_events() {
        events.entry(nation_id).or_default().push(event);
    }
    let nations = world
        .nations()
        .iter()
        .map(|nation| {
            let id = nation.id();
            let settlements = world.nations().settlements_of(id);
            let taxes = taxes.remove(&id).unwrap_or_default();
            let upkeep = upkeep.remove(&id).unwrap_or_default();
            let events = events.remove(&id).unwrap_or_default();
            let military = MilitaryTurnReport {
                upkeep: army_upkeep.remove(&id).unwrap_or_default(),
                withdrawals: war.withdrawals.remove(&id).unwrap_or_default(),
                marches: war.marches.remove(&id).unwrap_or_default(),
                battles: war.battles.remove(&id).unwrap_or_default(),
                recruits_joined: recruits.remove(&id).unwrap_or_default(),
            };
            let weariness = weariness.remove(&id).unwrap_or_default();
            (
                id,
                NationTurnReport::closing(
                    nation,
                    settlements,
                    taxes,
                    upkeep,
                    events,
                    military,
                    weariness,
                ),
            )
        })
        .collect();
    Ok(SimulationTurnReport {
        turn,
        nation_decisions,
        nations,
        decisions,
        settlements,
        execution,
    })
}

fn add_totals(totals: &mut MaterialTotals, added: &MaterialTotals) {
    for (resource, &amount) in added {
        *totals.entry(resource.clone()).or_default() += amount;
    }
}

#[cfg(test)]
mod tests {
    use super::super::Simulation;
    use super::*;
    use crate::world::{Map, Province, World, terrain::area::Area};

    #[test]
    fn all_settlements_are_validated_before_decisions_or_economic_mutations() {
        use super::super::{SettlementAction, SettlementDecision};
        use crate::application::turn_contract::{TurnErrorCode, TurnRequest, step};
        use crate::buildings::definition::BuildingDefinition;
        use crate::ids::ProjectId;
        use crate::settlement::{Settlement, projects::ProjectCost};
        use crate::world::{Position, WorldError};
        use std::collections::HashMap;
        use std::sync::Arc;

        let mut world = World::new(
            Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![10, 20, 20]),
            vec![Province::new(10), Province::new(20)],
        );
        let wood = world.resource_catalog().resolve("wood").unwrap();
        let definition = Arc::new(
            BuildingDefinition::new("house", "House", 1, 0, vec![], ProjectCost::default())
                .unwrap(),
        );
        for (province, id, x, capital_x) in [(10, 1, 0, 0), (20, 2, 1, 2)] {
            let mut settlement = Settlement::new(SettlementId(id), 100, 0, Arc::default());
            settlement.deposit(wood.clone(), 5);
            world
                .add_settlement_at(province, Position { x: capital_x, y: 0 }, settlement)
                .unwrap();
            world
                .queue_construction(
                    SettlementId(id),
                    ProjectId(7),
                    Position { x, y: 0 },
                    definition.clone(),
                    ProjectCost {
                        needed_resources: HashMap::from([(wood.clone(), 1)]),
                        turn_cost: 2,
                    },
                )
                .unwrap();
        }
        world
            .set_tile_province(Position { x: 1, y: 0 }, 10)
            .unwrap();
        let mut simulation = Simulation::new(world).unwrap();
        simulation
            .queue_decision(SettlementDecision::new(
                SettlementId(1),
                vec![SettlementAction::CancelProject {
                    project_id: ProjectId(7),
                }],
            ))
            .unwrap();
        for _ in 0..2 {
            assert!(matches!(
                simulation.step(),
                Err(SimulationError::World {
                    settlement_id: SettlementId(2),
                    error: WorldError::SettlementOutsideProvince { .. }
                })
            ));
            assert_eq!(simulation.current_turn(), 0);
            assert_eq!(simulation.pending_decisions[&SettlementId(1)].len(), 1);
            for settlement in simulation.settlements() {
                assert_eq!(settlement.inventory().amount(wood.clone()), 5);
                assert_eq!(
                    settlement.active_projects()[0].remaining_cost().turn_cost,
                    2
                );
            }
        }
        let error = step(
            &mut simulation,
            1,
            TurnRequest {
                turn: 0,
                nation_decisions: vec![crate::simulation::NationDecision::new(
                    crate::ids::NationId(0),
                    vec![crate::simulation::NationAction::SetTaxRate { rate: 0.1 }],
                )],
                settlement_decisions: vec![SettlementDecision::new(
                    SettlementId(1),
                    vec![SettlementAction::ClearMarketOffers],
                )],
            },
        )
        .unwrap_err();
        assert_eq!(error.code, TurnErrorCode::PreflightFailed);
        assert_eq!(error.turn, Some(0));

        assert_eq!(simulation.pending_decisions[&SettlementId(1)].len(), 1);
        simulation
            .world
            .set_tile_province(Position { x: 1, y: 0 }, 20)
            .unwrap();
        let report = simulation.step().unwrap();
        assert_eq!(report.decisions.len(), 1);
        assert!(report.nation_decisions.is_empty());
        assert!(report.decisions[0].results[0].is_applied());
        assert!(
            simulation
                .world()
                .settlement(SettlementId(1))
                .unwrap()
                .active_projects()
                .is_empty()
        );
        assert_eq!(
            simulation
                .world()
                .settlement(SettlementId(2))
                .unwrap()
                .active_projects()[0]
                .remaining_cost()
                .turn_cost,
            1
        );
        assert_eq!(simulation.current_turn(), 1);
    }

    #[test]
    fn exhausted_counter_rejects_step_without_mutating_state_or_decisions() {
        let world = World::new(
            Map::new(1, 1, vec![Area::new(0.5, 0.5)], vec![0]),
            vec![Province::new(0)],
        );
        let mut simulation = Simulation::new(world).unwrap();
        simulation
            .add_settlement(
                0,
                crate::settlement::Settlement::new(
                    SettlementId(1),
                    100,
                    0,
                    std::sync::Arc::default(),
                ),
            )
            .unwrap();
        simulation
            .queue_decision(super::super::SettlementDecision::new(
                SettlementId(1),
                vec![super::super::SettlementAction::CancelProject {
                    project_id: crate::ids::ProjectId(7),
                }],
            ))
            .unwrap();
        simulation.world.set_completed_turn(u64::MAX);
        assert_eq!(
            simulation.step().unwrap_err(),
            SimulationError::TurnOverflow
        );
        assert_eq!(simulation.current_turn(), u64::MAX);
        assert_eq!(simulation.pending_decisions[&SettlementId(1)].len(), 1);
    }
}
