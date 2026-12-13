use serde_json::{Value, json};
use simulation_core::application::scenario::Scenario;
use simulation_core::application::turn_contract::{
    OwnerChange, TurnErrorCode, TurnRequest, observe, observe_with_contract, step,
    step_with_contract,
};
use simulation_core::buildings::passive::{BuildingPlacementLimit, PassiveBuildingRules};
use simulation_core::buildings::{catalog::BuildingCatalog, definition::BuildingDefinition};
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::military::UnitTypeId;
use simulation_core::settlement::Settlement;
use simulation_core::settlement::observation::SettlementObservation;
use simulation_core::simulation::{
    NationAction, NationActionEffect, NationActionOutcome, NationDecision, Simulation,
};
use simulation_core::spatial::site::SiteRequirements;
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
        "turn": 0,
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
        let opening = observe(&scenario.simulation, scenario.turn_limit);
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
        let result = step(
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
        ("turn", json!(1), TurnErrorCode::StaleTurn),
        (
            "nation_decisions",
            json!([{"nation_id": 99}]),
            TurnErrorCode::InvalidBatch,
        ),
        (
            "settlement_decisions",
            json!([{"settlement_id": 99}]),
            TurnErrorCode::InvalidBatch,
        ),
        (
            "nation_decisions",
            json!([{"nation_id": 0}, {"nation_id": 0}]),
            TurnErrorCode::InvalidBatch,
        ),
        (
            "settlement_decisions",
            json!([{"settlement_id": 0}, {"settlement_id": 0}]),
            TurnErrorCode::InvalidBatch,
        ),
    ] {
        let mut batch = request();
        batch[field] = value;
        bad.push((batch, code));
    }
    let before = serde_json::to_value(observe(&scenario.simulation, 1)).unwrap();
    for (batch, code) in bad {
        let error = step(
            &mut scenario.simulation,
            1,
            serde_json::from_value(batch).unwrap(),
        )
        .unwrap_err();
        assert_eq!((error.code, error.turn), (code, Some(0)));
        assert_eq!(
            serde_json::to_value(observe(&scenario.simulation, 1)).unwrap(),
            before
        );
    }
    let closed = step(
        &mut scenario.simulation,
        1,
        TurnRequest {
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
    let error = step(
        &mut scenario.simulation,
        1,
        serde_json::from_value(batch).unwrap(),
    )
    .unwrap_err();
    assert_eq!(
        (error.code, error.turn),
        (TurnErrorCode::EpisodeEnded, Some(1))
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
        let reply = step(
            &mut simulation,
            10,
            TurnRequest {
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
                vec![OwnerChange {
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

fn simulation() -> Simulation {
    let mut world = World::new(
        Map::new(2, 1, vec![Area::new(0.5, 0.5); 2], vec![10, 20]),
        vec![Province::new(10), Province::new(20)],
    );
    world
        .add_settlement(10, Settlement::new(SettlementId(1), 100, 5, Arc::default()))
        .unwrap();
    let mut seller = Settlement::new(SettlementId(2), 100, 5, Arc::default());
    seller.deposit_gold(17);
    world.add_settlement(20, seller).unwrap();
    Simulation::new(world).unwrap()
}

#[test]
fn construction_choices_group_only_sites_that_satisfy_each_blueprint() {
    let settlement_id = SettlementId(1);
    let land = Area::new(0.5, 0.5);
    let ocean = Area::new(0.1, 0.5);
    let mut world = World::new(
        Map::new(4, 1, vec![ocean, land, land, land], vec![10; 4]),
        vec![Province::new(10)],
    );
    world
        .add_settlement(10, Settlement::new(settlement_id, 100, 5, Arc::default()))
        .unwrap();
    let farm = BuildingDefinition::new("farm", "Farm", 1, 0, vec![], Default::default()).unwrap();
    let mill = BuildingDefinition::new("mill", "Mill", 1, 0, vec![], Default::default())
        .unwrap()
        .with_site_requirements(SiteRequirements::default().requiring_coast())
        .with_passive_rules(PassiveBuildingRules {
            limit: Some(BuildingPlacementLimit {
                group: "mills".into(),
                maximum: 1,
            }),
            ..PassiveBuildingRules::default()
        });
    let mut catalog = BuildingCatalog::default();
    catalog.register(mill);
    catalog.register(farm);
    world.set_building_catalog(catalog);
    let mut simulation = Simulation::new(world).unwrap();
    let contract = serde_json::from_value(json!({"version": 1})).unwrap();
    let opening =
        || serde_json::to_value(observe_with_contract(&simulation, 1, Some(contract))).unwrap();
    let observed = opening();
    assert_eq!(observed, opening());
    assert_eq!(observed["decision_contract"]["command_limit"], 4);
    assert_eq!(
        observed["decision_contract"]["settlements"]["1"],
        json!({
            "construct": [
                {"building_type": "farm", "sites": [1, 2, 3], "limit_group": null},
                {"building_type": "mill", "sites": [1], "limit_group": "mills"}
            ],
            "construction_limits": {"mills": 1}
        })
    );
    let request = serde_json::from_value(json!({
        "turn": 0,
        "nation_decisions": [],
        "settlement_decisions": [{"settlement_id": 1, "actions": [
            {"type": "construct", "building_type": "mill", "position": {"x": 2, "y": 0}},
            {"type": "construct", "building_type": "farm", "position": {"x": 2, "y": 0}},
            {"type": "construct", "building_type": "mill", "position": {"x": 1, "y": 0}}
        ]}]
    }))
    .unwrap();
    let result = step_with_contract(&mut simulation, 1, request, Some(contract)).unwrap();
    let outcomes: Vec<_> = result.settlement_decisions[0]
        .results
        .iter()
        .map(|result| result.is_applied())
        .collect();
    assert_eq!(outcomes, [false, true, true]);
    let closing = serde_json::to_value(result.state).unwrap();
    assert_eq!(
        closing["decision_contract"]["settlements"]["1"],
        json!({
            "construct": [{"building_type": "farm", "sites": [3], "limit_group": null}],
            "construction_limits": {}
        })
    );
}

#[test]
fn a_json_batch_runs_one_turn_with_applied_and_rejected_actions() {
    let mut simulation = simulation();
    let before = serde_json::to_value(observe(&simulation, 1)).unwrap();
    assert_eq!(before["turn"], 0);
    assert_eq!(before["episode_ended"], false);
    assert_eq!(
        before["settlement_action_types"],
        json!([
            "construct",
            "upgrade",
            "cancel_project",
            "set_building_workers",
            "set_storage_order",
            "publish_market_offers",
            "clear_market_offers",
            "order_caravan",
            "demolish",
            "set_building_recipe"
        ])
    );
    assert_eq!(before["settlement_observations"]["1"]["gold"], 0);
    assert_eq!(before["settlement_observations"]["2"]["gold"], 17);
    let partner = &before["settlement_observations"]["1"]["trade_partners"][0];
    assert_eq!(partner["settlement_id"], 2);
    assert!(partner.get("gold").is_none());
    assert!(partner.get("inventory").is_none());
    assert!(before.get("action_mask").is_none());
    assert!(
        before["settlement_observations"]["1"]
            .get("action_mask")
            .is_none()
    );

    let raw = r#"{
      "turn": 0,
      "nation_decisions": [],
      "settlement_decisions": [{"settlement_id": 1, "actions": [
        {"type": "clear_market_offers"},
        {"type": "order_caravan", "receiver_id": 2, "offers": [
          {"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}
        ]}
      ]}]
    }"#;
    let request = serde_json::from_str(raw).unwrap();
    let echoed: Value = serde_json::to_value(&request).unwrap();
    assert_eq!(echoed, serde_json::from_str::<Value>(raw).unwrap());
    let response = serde_json::to_value(step(&mut simulation, 1, request).unwrap()).unwrap();
    assert_eq!(
        response["state"]["settlement_action_types"],
        before["settlement_action_types"]
    );
    assert_eq!(response["state"]["turn"], 1);
    assert_eq!(response["state"]["episode_ended"], true);
    assert_eq!(
        response["settlement_decisions"].as_array().unwrap().len(),
        1
    );
    assert_eq!(response["settlement_decisions"][0]["settlement_id"], 1);
    assert_eq!(
        response["settlement_decisions"][0]["results"],
        json!([
            {"index": 0, "kind": "clear_market_offers", "outcome": {
                "status": "applied", "effect": {"effect": "market_offers_cleared"}
            }},
            {"index": 1, "kind": "order_caravan", "outcome": {
                "status": "rejected", "error": {"reason": "insufficient_gold", "requested": 3, "available": 0}
            }}
        ])
    );
    let local: SettlementObservation =
        serde_json::from_value(response["state"]["settlement_observations"]["1"].clone()).unwrap();
    assert_eq!(local.turn, 1);
    assert_eq!(local.gold, 0);
    assert_eq!(local.trade.caravans_in_transit, 0);
    assert_eq!(response["state"]["settlement_observations"]["2"]["turn"], 1);
}
