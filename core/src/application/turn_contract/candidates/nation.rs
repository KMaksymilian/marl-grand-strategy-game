//! Opening-state domains for national policy, diplomacy and military orders.

use super::{ActionDomains, NationObservation, Parameter};
use crate::economy::ResourceType;
use crate::nation::decree::DecreeState;
use crate::nation::diplomacy::{Relation, Treaty};
use crate::world::World;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet, VecDeque};

pub(super) fn actions(world: &World, observation: &NationObservation) -> ActionDomains {
    let mut actions = BTreeMap::from([(
        "set_tax_rate",
        vec![vec![Parameter::values(
            "rate_percent",
            [0, 10, 20, 30, 40, 50],
        )]],
    )]);
    decree_actions(observation, &mut actions);
    diplomatic_actions(observation, &mut actions);
    military_actions(world, observation, &mut actions);
    actions
}

pub(super) fn complete_actions(world: &World, observation: &NationObservation) -> ActionDomains {
    let mut actions = actions(world, observation);
    actions.insert(
        "set_tax_rate",
        vec![
            vec![Parameter::range("rate_bits", 0, u64::from(1f32.to_bits()))],
            vec![Parameter::values("rate_bits", [(-0.0f32).to_bits()])],
        ],
    );
    if observation.settlements.is_empty() {
        return actions;
    }
    let gold = observation.treasury.min(u64::from(u32::MAX));
    let recipient_and_gold = || {
        vec![
            Parameter::values(
                "settlement_id",
                observation
                    .settlements
                    .iter()
                    .map(|settlement| settlement.settlement_id),
            ),
            Parameter::range("gold", 0, gold),
        ]
    };
    let mut rows = Vec::new();
    if gold > 0 {
        // The empty string is the row marker for gold-only choices.
        let mut row = recipient_and_gold();
        row.extend([
            Parameter::values("resource", [""]),
            Parameter::range("amount", 0, 0),
        ]);
        rows.push(row);
    }
    // Keep Rust's BTreeMap order so the packet can project what fits in the warehouse.
    for (resource, &amount) in &observation.stock {
        if resource == &ResourceType::Labour || amount == 0 {
            continue;
        }
        let mut row = recipient_and_gold();
        row.extend([
            Parameter::values("resource", [resource]),
            Parameter::range("amount", 1, u64::from(amount)),
        ]);
        rows.push(row);
    }
    if !rows.is_empty() {
        actions.insert("subsidize", rows);
    }
    actions
}

fn insert_values<T: Serialize>(
    actions: &mut ActionDomains,
    action: &'static str,
    name: &'static str,
    values: impl IntoIterator<Item = T>,
) {
    let values: Vec<_> = values.into_iter().collect();
    if !values.is_empty() {
        actions.insert(action, vec![vec![Parameter::values(name, values)]]);
    }
}

fn decree_actions(observation: &NationObservation, actions: &mut ActionDomains) {
    let decrees = &observation.decrees;
    if decrees.used_slots < decrees.slots {
        insert_values(
            actions,
            "enact_decree",
            "decree",
            decrees
                .upkeep
                .keys()
                .filter(|decree| !decrees.states.contains_key(*decree)),
        );
    }
    let revocable = decrees.states.iter().filter_map(|(decree, state)| {
        matches!(state, DecreeState::Active { turns_active } if *turns_active >= decrees.minimum_active_turns)
            .then_some(decree)
    });
    insert_values(actions, "revoke_decree", "decree", revocable);
}

fn diplomatic_actions(observation: &NationObservation, actions: &mut ActionDomains) {
    let diplomacy = &observation.diplomacy;
    let actor = observation.nation_id;
    let pending: BTreeSet<_> = diplomacy
        .outgoing_proposals
        .iter()
        .map(|proposal| (proposal.to, proposal.treaty))
        .collect();
    let warning: BTreeSet<_> = diplomacy.warning_period.iter().copied().collect();
    let mut unilateral = BTreeMap::<_, Vec<_>>::new();
    let mut proposal_targets = BTreeMap::<_, Vec<_>>::new();
    for (&target, info) in &diplomacy.relations {
        let relation = info.relation;
        if matches!(relation, Relation::Neutral | Relation::Embargo { .. })
            && !warning.contains(&target)
        {
            unilateral.entry("declare_war").or_default().push(target);
        }
        let action = match relation {
            Relation::Neutral => Some("declare_embargo"),
            Relation::Embargo { imposed_by } if imposed_by == actor => Some("lift_embargo"),
            Relation::TradeAgreement => Some("break_trade_agreement"),
            Relation::Alliance => Some("break_alliance"),
            _ => None,
        };
        if let Some(action) = action {
            unilateral.entry(action).or_default().push(target);
        }
        let treaties: Vec<_> = [Treaty::TradeAgreement, Treaty::Alliance, Treaty::Peace]
            .into_iter()
            .filter(|&treaty| {
                treaty.can_start_from(relation) && !pending.contains(&(target, treaty))
            })
            .collect();
        if !treaties.is_empty() {
            proposal_targets.entry(treaties).or_default().push(target);
        }
    }
    for (action, targets) in unilateral {
        insert_values(actions, action, "target", targets);
    }
    if !proposal_targets.is_empty() {
        actions.insert(
            "propose_treaty",
            proposal_targets
                .into_iter()
                .map(|(treaties, targets)| {
                    vec![
                        Parameter::values("target", targets),
                        Parameter::values("treaty", treaties),
                    ]
                })
                .collect(),
        );
    }
    let incoming: BTreeSet<_> = diplomacy
        .incoming_proposals
        .iter()
        .filter(|proposal| proposal.answerable)
        .map(|proposal| (proposal.from, proposal.treaty))
        .collect();
    if !incoming.is_empty() {
        actions.insert(
            "respond_to_proposal",
            incoming
                .into_iter()
                .map(|(proposer, treaty)| {
                    let can_accept = diplomacy
                        .relations
                        .get(&proposer)
                        .is_some_and(|info| treaty.can_start_from(info.relation));
                    let accept = if can_accept {
                        &[false, true][..]
                    } else {
                        &[false]
                    };
                    vec![
                        Parameter::values("proposer", [proposer]),
                        Parameter::values("treaty", [treaty]),
                        Parameter::values("accept", accept),
                    ]
                })
                .collect(),
        );
    }
}

fn military_actions(world: &World, observation: &NationObservation, actions: &mut ActionDomains) {
    let recruit = recruitment_domains(world, observation);
    if !recruit.is_empty() {
        actions.insert("recruit_units", recruit);
    }
    let actor = observation.nation_id;
    let armies = &observation.military.armies;
    let owned_provinces: BTreeSet<_> = observation
        .settlements
        .iter()
        .map(|settlement| settlement.province_id)
        .collect();
    let disband = armies
        .iter()
        .filter(|army| owned_provinces.contains(&army.province_id))
        .map(|army| army.army_id);
    insert_values(actions, "disband_army", "army_id", disband);

    let mut in_province = BTreeMap::<_, Vec<_>>::new();
    for army in armies {
        in_province
            .entry(army.province_id)
            .or_default()
            .push(army.army_id);
    }
    let mut merges = Vec::new();
    let mut marches = Vec::new();
    for (province, ids) in in_province {
        if ids.len() > 1 {
            for &id in &ids {
                merges.push(vec![
                    Parameter::values("army_id", [id]),
                    Parameter::values("into", ids.iter().copied().filter(|&into| into != id)),
                ]);
            }
        }
        marches.push(vec![
            Parameter::values("army_id", ids),
            Parameter::values("province_id", reachable_provinces(world, actor, province)),
        ]);
    }
    if !merges.is_empty() {
        actions.insert("merge_armies", merges);
    }
    if !marches.is_empty() {
        actions.insert("move_army", marches);
    }
    let splits: Vec<_> = armies
        .iter()
        .filter(|army| army.units.len() > 1)
        .map(|army| {
            vec![
                Parameter::values("army_id", [army.army_id]),
                Parameter::range("unit_index", 0, (army.units.len() - 1) as u64),
            ]
        })
        .collect();
    if !splits.is_empty() {
        actions.insert("split_army", splits);
    }
}

fn recruitment_domains(world: &World, observation: &NationObservation) -> Vec<Vec<Parameter>> {
    let catalog = world.unit_catalog();
    let rules = catalog.rules();
    let instant = observation.decrees.effects.instant_recruitment || rules.recruitment_turns == 0;
    let mut definitions: Vec<_> = catalog.definitions().iter().collect();
    definitions.sort_unstable_by_key(|definition| definition.id());
    // Equipment limits apply to every eligible settlement. Keep the range grouped
    // by the upper bound rather than emitting one row per possible command.
    let equipment_limits: Vec<_> = definitions
        .into_iter()
        .map(|definition| {
            let max = definition
                .equipment()
                .iter()
                .filter(|&(_, &cost)| cost != 0)
                .map(|(resource, cost)| {
                    observation.stock.get(resource).copied().unwrap_or(0) / cost
                })
                .min()
                .unwrap_or(u32::MAX);
            (definition.id(), max)
        })
        .collect();
    let mut rows = Vec::new();
    for settlement in &observation.settlements {
        let id = settlement.settlement_id;
        let Some(pool) = observation.military.conscription.get(&id) else {
            continue;
        };
        let available = pool.available.min(settlement.population) / rules.soldiers_per_unit;
        if available == 0
            || (instant
                && !world
                    .armies()
                    .can_station(observation.nation_id, settlement.province_id))
        {
            continue;
        }
        let mut units_by_limit = BTreeMap::<_, Vec<_>>::new();
        for &(unit, equipment_limit) in &equipment_limits {
            let max = available.min(equipment_limit);
            if max > 0 {
                units_by_limit.entry(max).or_default().push(unit);
            }
        }
        for (max, units) in units_by_limit {
            rows.push(vec![
                Parameter::values("settlement_id", [id]),
                Parameter::values("unit", units),
                Parameter::range("units", 1, u64::from(max)),
            ]);
        }
    }
    rows
}

fn reachable_provinces(
    world: &World,
    nation: crate::ids::NationId,
    from: usize,
) -> BTreeSet<usize> {
    let mut reachable = BTreeSet::from([from]);
    let mut pending = VecDeque::from([from]);
    while let Some(province) = pending.pop_front() {
        for next in world.province_graph().neighbors(province) {
            if world.may_enter(nation, next) && reachable.insert(next) {
                pending.push_back(next);
            }
        }
    }
    reachable
}
