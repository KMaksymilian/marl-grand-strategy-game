//! A small scripted world for trying the map view: the scenario
//! `scenarios/viewer-demo.toml` and a script for its nations, which ally,
//! trade, impose an embargo, go to war and make peace, so that every map mode
//! and marker has something to show. Nothing here is a policy for real games.
//!
//! The six settlements (IDs 0–5, provinces 0–5) each start as a nation:
//! - 0 and 1 ally;
//! - 2 and 5 sign a trade agreement, and 2 imposes an embargo on 3;
//! - 3 declares war on 4, raises levies and conquers it;
//! - 5 declares war on 1 (whose ally 0 joins), then makes peace: a truce.
use super::runner::NationScript;
use simulation_core::application::scenario::Scenario;
use simulation_core::economy::MATERIAL_UNITS_PER_DISPLAY_UNIT;
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::military::UnitTypeId;
use simulation_core::nation::diplomacy::{Relation, Treaty};
use simulation_core::simulation::{NationAction, NationDecision, Simulation};
use std::collections::BTreeMap;
use std::path::Path;

pub const DEMO_SCENARIO: &str = "scenarios/viewer-demo.toml";

/// Gold and grain each nation starts with, for the upkeep of its armies.
const TREASURY: u32 = 20_000;
const GRAIN_DISPLAY_UNITS: u32 = 200;
/// Two units of 50: the conscription pool of settlement 3 (10% of 1000 people).
const LEVIES: u32 = 2;
/// When nation 5 goes to war with nation 1, and when it offers peace.
const SECOND_WAR: u64 = 4;
const PEACE: u64 = 10;

/// Loads the demo scenario (with its opening decisions queued) and the script.
pub fn load(path: &Path) -> Result<(Simulation, DemoScript), String> {
    let scenario = Scenario::load(path).map_err(|error| error.to_string())?;
    let mut world = scenario.simulation.into_world();
    let nations = (0..6)
        .map(|id| {
            world
                .settlement_owner(SettlementId(id))
                .ok_or_else(|| format!("the demo needs settlement {id}"))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let grain = world
        .resource_catalog()
        .resolve("grain")
        .ok_or("the demo needs grain")?;
    for &nation in &nations {
        let units = GRAIN_DISPLAY_UNITS * MATERIAL_UNITS_PER_DISPLAY_UNIT;
        world
            .deposit_nation_gold(nation, TREASURY)
            .and_then(|_| world.deposit_nation_resource(nation, grain.clone(), units))
            .map_err(|error| format!("nation {nation}: {error:?}"))?;
    }
    let mut simulation = Simulation::new(world).map_err(|error| error.to_string())?;
    for decision in scenario.opening_decisions {
        simulation
            .queue_decision(decision)
            .map_err(|error| format!("opening decision: {error:?}"))?;
    }
    Ok((simulation, DemoScript { nations }))
}

pub struct DemoScript {
    /// The nation of settlement i at the start.
    nations: Vec<NationId>,
}

impl NationScript for DemoScript {
    fn decide(&mut self, simulation: &Simulation) -> Vec<NationDecision> {
        let world = simulation.world();
        let turn = simulation.current_turn();
        let n = |index: usize| self.nations[index];
        let mut actions: BTreeMap<NationId, Vec<NationAction>> = BTreeMap::new();
        let mut act = |nation: NationId, action: NationAction| {
            actions.entry(nation).or_default().push(action);
        };
        let propose = |target, treaty| NationAction::ProposeTreaty { target, treaty };
        let accept = |proposer, treaty| NationAction::RespondToProposal {
            proposer,
            treaty,
            accept: true,
        };
        match turn {
            0 => {
                act(n(0), propose(n(1), Treaty::Alliance));
                act(n(2), propose(n(5), Treaty::TradeAgreement));
                act(n(2), NationAction::DeclareEmbargo { target: n(3) });
                act(n(3), NationAction::DeclareWar { target: n(4) });
                act(
                    n(3),
                    NationAction::RecruitUnits {
                        settlement_id: SettlementId(3),
                        unit: UnitTypeId::new("levy").expect("a valid unit ID"),
                        units: LEVIES,
                    },
                );
            }
            1 => {
                act(n(1), accept(n(0), Treaty::Alliance));
                act(n(5), accept(n(2), Treaty::TradeAgreement));
            }
            SECOND_WAR => act(n(5), NationAction::DeclareWar { target: n(1) }),
            PEACE => act(n(5), propose(n(1), Treaty::Peace)),
            _ if turn == PEACE + 1 => act(n(1), accept(n(5), Treaty::Peace)),
            _ => {}
        }
        // The army of nation 3 marches on settlement 4 while they are at war.
        let at_war = matches!(world.diplomacy().relation(n(3), n(4)), Relation::War { .. });
        if at_war && world.settlement_owner(SettlementId(4)) == Some(n(4)) {
            for army in world.armies().of_nation(n(3)) {
                if army.province() != 4 && army.destination().is_none() {
                    act(
                        n(3),
                        NationAction::MoveArmy {
                            army_id: army.id(),
                            province_id: 4,
                        },
                    );
                }
            }
        }
        actions
            .into_iter()
            .filter(|&(nation, _)| world.nation(nation).is_some())
            .map(|(nation, actions)| NationDecision::new(nation, actions))
            .collect()
    }
}
