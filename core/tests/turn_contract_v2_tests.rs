use serde_json::{Value, json};
use simulation_core::application::scenario::Scenario;
use simulation_core::application::turn_contract_v2::{
    OwnerChangeV2, TurnErrorCodeV2, TurnRequestV2, observe_v2, step_v2,
};
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::military::UnitTypeId;
use simulation_core::settlement::Settlement;
use simulation_core::simulation::{
    NationAction, NationActionEffect, NationActionOutcome, NationDecision, Simulation,
};
use simulation_core::world::{Map, Province, World, terrain::area::Area};
use std::path::Path;
use std::sync::Arc;

fn smoke() -> Scenario {
    Scenario::load_without_opening_decisions(
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/ml-brains-smoke.toml"),
        None,
    )
    .unwrap()
}

fn request() -> Value {
    json!({
        "version": 2, "turn": 0,
        "nation_decisions": [{
            "nation_id": 0, "actions": [{"type": "subsidize", "settlement_id": 0, "gold": 3}]
        }],
        "settlement_decisions": [
            {"settlement_id": 1, "actions": [{"type": "clear_market_offers"}]},
            {"settlement_id": 0, "actions": [{
                "type": "order_caravan", "receiver_id": 1,
                "offers": [{"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}]
            }]}
        ]
    })
}

#[test]
fn one_nation_and_two_settlements_share_the_opening_and_resolve_in_one_turn() {
    for subsidy in [true, false] {
        let mut scenario = smoke();
        let opening = observe_v2(&scenario.simulation, scenario.turn_limit);
        assert_eq!(opening.turn, 0);
        assert_eq!(opening.nation_observations.len(), 1);
        assert_eq!(opening.nation_observations[&NationId(0)].treasury, 3);
        assert_eq!(opening.settlement_observations.len(), 2);
        for id in [SettlementId(0), SettlementId(1)] {
            assert_eq!(
                opening.settlement_observations[&id].nation.nation_id,
                NationId(0)
            );
        }
        assert_eq!(opening.settlement_observations[&SettlementId(0)].gold, 0);

        let mut batch = request();
        if !subsidy {
            batch["nation_decisions"] = json!([]);
        }
        let result = step_v2(
            &mut scenario.simulation,
            scenario.turn_limit,
            serde_json::from_value(batch).unwrap(),
        )
        .unwrap();
        assert_eq!(result.state.turn, 1);
        assert!(result.state.episode_ended);
        assert_eq!(result.nation_decisions.len(), usize::from(subsidy));
        if subsidy {
            assert!(result.nation_decisions[0].results[0].is_applied());
        }
        let [a, b] = result.settlement_decisions.as_slice() else {
            panic!("expected exactly two settlement decisions");
        };
        assert_eq!(
            (a.settlement_id, b.settlement_id),
            (SettlementId(0), SettlementId(1))
        );
        assert!(b.results[0].is_applied());
        assert_eq!(a.results[0].is_applied(), subsidy);
        if !subsidy {
            let action = serde_json::to_value(&a.results[0]).unwrap();
            assert_eq!(action["outcome"]["error"]["reason"], "insufficient_gold");
        }
    }
}

#[test]
fn invalid_batches_leave_no_actions_behind() {
    let mut scenario = smoke();
    let mut bad = Vec::new();
    for (field, value, code) in [
        ("version", json!(1), TurnErrorCodeV2::UnsupportedVersion),
        ("turn", json!(1), TurnErrorCodeV2::StaleTurn),
        (
            "nation_decisions",
            json!([{"nation_id": 99}]),
            TurnErrorCodeV2::InvalidBatch,
        ),
        (
            "settlement_decisions",
            json!([{"settlement_id": 99}]),
            TurnErrorCodeV2::InvalidBatch,
        ),
        (
            "nation_decisions",
            json!([{"nation_id": 0}, {"nation_id": 0}]),
            TurnErrorCodeV2::InvalidBatch,
        ),
        (
            "settlement_decisions",
            json!([{"settlement_id": 0}, {"settlement_id": 0}]),
            TurnErrorCodeV2::InvalidBatch,
        ),
    ] {
        let mut batch = request();
        batch[field] = value;
        bad.push((batch, code));
    }
    let before = serde_json::to_value(observe_v2(&scenario.simulation, 1)).unwrap();
    for (batch, code) in bad {
        let error = step_v2(
            &mut scenario.simulation,
            1,
            serde_json::from_value(batch).unwrap(),
        )
        .unwrap_err();
        assert_eq!((error.code, error.turn), (code, Some(0)));
        assert_eq!(
            serde_json::to_value(observe_v2(&scenario.simulation, 1)).unwrap(),
            before
        );
    }
    let closed = step_v2(
        &mut scenario.simulation,
        1,
        TurnRequestV2 {
            version: 2,
            turn: 0,
            nation_decisions: vec![],
            settlement_decisions: vec![],
        },
    )
    .unwrap();
    assert!(closed.nation_decisions.is_empty());
    assert!(closed.settlement_decisions.is_empty());
    let mut batch = request();
    batch["turn"] = json!(1);
    let error = step_v2(
        &mut scenario.simulation,
        1,
        serde_json::from_value(batch).unwrap(),
    )
    .unwrap_err();
    assert_eq!(
        (error.code, error.turn),
        (TurnErrorCodeV2::EpisodeEnded, Some(1))
    );
}

#[test]
fn conquest_reports_the_new_owner_and_the_departing_nations_opening_result() {
    let attacker = NationId(0);
    let defender = NationId(1);
    let home = SettlementId(1);
    let target = SettlementId(2);
    let mut world = World::new(
        Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![10, 20]),
        vec![Province::new(10), Province::new(20)],
    );
    for (province, id, population) in [(10, home, 5_000), (20, target, 1_000)] {
        world
            .add_settlement(
                province,
                Settlement::new(id, 100, population, Arc::default()),
            )
            .unwrap();
    }
    world.set_national_stock_capacity_per_settlement(300_000);
    world.deposit_nation_gold(attacker, 2_000).unwrap();
    for (resource, amount) in [("grain", 200_000), ("bronze", 11_000), ("planks", 11_000)] {
        let resource = world.resource_catalog().resolve(resource).unwrap();
        world
            .deposit_nation_resource(attacker, resource, amount)
            .unwrap();
    }
    let mut simulation = Simulation::new(world).unwrap();
    simulation
        .queue_nation_decision(NationDecision::new(
            attacker,
            vec![NationAction::RecruitUnits {
                settlement_id: home,
                unit: UnitTypeId::new("spearmen").unwrap(),
                units: 4,
            }],
        ))
        .unwrap();
    simulation.step().unwrap();
    let ready = simulation.step().unwrap();
    let army = ready.nations[&attacker].military.recruits_joined[0].army_id;
    simulation
        .queue_nation_decision(NationDecision::new(
            attacker,
            vec![
                NationAction::DeclareWar { target: defender },
                NationAction::MoveArmy {
                    army_id: army,
                    province_id: 20,
                },
            ],
        ))
        .unwrap();

    for turn in 2..6 {
        let reply = step_v2(
            &mut simulation,
            10,
            TurnRequestV2 {
                version: 2,
                turn,
                nation_decisions: vec![NationDecision::new(
                    defender,
                    vec![NationAction::SetTaxRate { rate: 0.1 }],
                )],
                settlement_decisions: vec![],
            },
        )
        .unwrap();
        let result = reply.nation_decisions.last().unwrap();
        assert_eq!(result.nation_id, defender);
        assert!(matches!(
            result.results[0].outcome,
            NationActionOutcome::Applied {
                effect: NationActionEffect::TaxRateSet { .. }
            }
        ));
        if turn == 5 {
            assert_eq!(reply.lifecycle.extinct_nation_ids, vec![defender]);
            assert_eq!(
                reply.lifecycle.owner_changes,
                vec![OwnerChangeV2 {
                    settlement_id: target,
                    from_nation_id: defender,
                    to_nation_id: attacker,
                }]
            );
            assert!(!reply.state.nation_observations.contains_key(&defender));
        } else {
            assert!(reply.lifecycle.extinct_nation_ids.is_empty());
            assert!(reply.lifecycle.owner_changes.is_empty());
        }
    }
}
