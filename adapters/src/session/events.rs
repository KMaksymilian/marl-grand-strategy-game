//! The events of one turn as lines for the event log.
use simulation_core::military::BattleSide;
use simulation_core::nation::diplomacy::{DiplomaticEvent, Treaty};
use simulation_core::simulation::{
    ActionOutcome, NationActionEffect, NationActionOutcome, SimulationTurnReport,
};
use std::collections::BTreeSet;

fn treaty(treaty: Treaty) -> &'static str {
    match treaty {
        Treaty::TradeAgreement => "a trade agreement",
        Treaty::Alliance => "an alliance",
        Treaty::Peace => "peace",
    }
}

/// Every nation reports the events that concern it, so an event between two
/// nations arrives twice; each one is described once, from one side.
fn diplomatic(nation: u32, event: &DiplomaticEvent) -> Option<String> {
    Some(match *event {
        DiplomaticEvent::WarDeclared { aggressor } => {
            format!("Nation {aggressor} declared war on nation {nation}")
        }
        DiplomaticEvent::WarJoined { enemy, .. } => {
            format!("Nation {nation} joined the war against nation {enemy}")
        }
        DiplomaticEvent::PeaceJoined { enemy, .. } => {
            format!("Nation {nation} made peace with nation {enemy}")
        }
        DiplomaticEvent::EmbargoDeclared { by } => {
            format!("Nation {by} imposed an embargo on nation {nation}")
        }
        DiplomaticEvent::EmbargoLifted { by } => {
            format!("Nation {by} lifted its embargo on nation {nation}")
        }
        DiplomaticEvent::TreatyBroken { by, treaty: broken } => {
            format!("Nation {by} broke {} with nation {nation}", treaty(broken))
        }
        DiplomaticEvent::ProposalAccepted { by, treaty: agreed } => {
            format!(
                "Nation {by} accepted {} with nation {nation}",
                treaty(agreed)
            )
        }
        DiplomaticEvent::ProposalRejected {
            by,
            treaty: refused,
        } => {
            format!(
                "Nation {by} rejected {} with nation {nation}",
                treaty(refused)
            )
        }
        DiplomaticEvent::TruceEnded { with } if nation < with.0 => {
            format!("The truce between nations {nation} and {with} ended")
        }
        // Proposals are answered (or expire) in a later turn and reported then;
        // the other side of an ended truce reports it as well.
        _ => return None,
    })
}

pub fn describe(report: &SimulationTurnReport) -> Vec<String> {
    // What each nation decided (by its agents or a script) and what came of
    // it; applied diplomacy is told by the diplomatic events below.
    let mut lines: Vec<String> = report
        .nation_decisions
        .iter()
        .flat_map(|decision| {
            decision
                .results
                .iter()
                .filter_map(|result| match &result.outcome {
                    NationActionOutcome::Applied {
                        effect: NationActionEffect::Diplomacy { .. },
                    } => None,
                    NationActionOutcome::Applied { effect } => {
                        Some(format!("Nation {}: {effect:?}", decision.nation_id))
                    }
                    NationActionOutcome::Rejected { error } => Some(format!(
                        "Nation {}: {:?} rejected: {error:?}",
                        decision.nation_id, result.kind
                    )),
                })
        })
        .collect();
    let mut seen = BTreeSet::new();
    for (nation, turn) in &report.nations {
        for event in &turn.diplomacy {
            if let Some(line) = diplomatic(nation.0, event)
                && seen.insert(line.clone())
            {
                lines.push(line);
            }
        }
    }

    let mut battles = BTreeSet::new();
    for turn in report.nations.values() {
        for battle in &turn.military.battles {
            if !battles.insert((battle.province_id, battle.settlement_id)) {
                continue;
            }
            let attackers: Vec<_> = battle.attackers.iter().map(ToString::to_string).collect();
            let winner = match battle.winner {
                BattleSide::Attackers => "the attackers won",
                BattleSide::Defenders => "the defenders held",
            };
            lines.push(format!(
                "Battle for settlement {} (province {}): nation(s) {} against nation {}, {winner}; \
                 losses {} / {}",
                battle.settlement_id,
                battle.province_id,
                attackers.join(", "),
                battle.defender,
                battle.attacker_losses,
                battle.defender_losses,
            ));
            if let Some(conqueror) = battle.conquered_by {
                lines.push(format!(
                    "Nation {conqueror} conquered settlement {}",
                    battle.settlement_id
                ));
            }
        }
    }

    for (nation, turn) in &report.nations {
        let joined = turn.military.recruits_joined.len();
        if joined > 0 {
            lines.push(format!("Nation {nation}: {joined} recruitment(s) finished"));
        }
        let deserted = turn.military.upkeep.deserted.len();
        if deserted > 0 {
            lines.push(format!("Nation {nation}: {deserted} unit(s) deserted"));
        }
    }

    let results = report
        .decisions
        .iter()
        .flat_map(|decision| &decision.results);
    let (applied, rejected) =
        results.fold((0, 0), |(applied, rejected), result| match result.outcome {
            ActionOutcome::Applied { .. } => (applied + 1, rejected),
            ActionOutcome::Rejected { .. } => (applied, rejected + 1),
        });
    if applied + rejected > 0 {
        lines.push(format!(
            "Settlement agents: {applied} action(s) applied, {rejected} rejected"
        ));
    }
    lines
}
