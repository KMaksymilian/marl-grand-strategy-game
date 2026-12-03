use serde_json::{Value, json};
use simulation_core::application::turn_contract::{
    TURN_CONTRACT_VERSION, TurnContractError, TurnRequestV1, observe, step,
};
use simulation_core::ids::SettlementId;
use simulation_core::settlement::Settlement;
use simulation_core::settlement::observation::SettlementObservation;
use simulation_core::simulation::{SettlementAction, SettlementDecision, Simulation};
use simulation_core::world::{Map, Province, World, terrain::area::Area};
use std::sync::Arc;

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
fn a_json_batch_runs_one_turn_with_applied_and_rejected_actions() {
    let mut simulation = simulation();
    let before = serde_json::to_value(observe(&simulation, 1)).unwrap();
    assert_eq!(before["version"], 1);
    assert_eq!(before["turn"], 0);
    assert_eq!(before["episode_ended"], false);
    assert_eq!(
        before["action_types"],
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
    assert_eq!(before["observations"]["1"]["gold"], 0);
    assert_eq!(before["observations"]["2"]["gold"], 17);
    let partner = &before["observations"]["1"]["trade_partners"][0];
    assert_eq!(partner["settlement_id"], 2);
    assert!(partner.get("gold").is_none());
    assert!(partner.get("inventory").is_none());
    assert!(before.get("action_mask").is_none());
    assert!(before["observations"]["1"].get("action_mask").is_none());

    let raw = r#"{
      "version": 1,
      "turn": 0,
      "decisions": [{"settlement_id": 1, "actions": [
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
    assert_eq!(response["state"]["action_types"], before["action_types"]);
    assert_eq!(response["state"]["turn"], 1);
    assert_eq!(response["state"]["episode_ended"], true);
    assert_eq!(response["decisions"].as_array().unwrap().len(), 1);
    assert_eq!(response["decisions"][0]["settlement_id"], 1);
    assert_eq!(
        response["decisions"][0]["results"],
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
        serde_json::from_value(response["state"]["observations"]["1"].clone()).unwrap();
    assert_eq!(local.turn, 1);
    assert_eq!(local.gold, 0);
    assert_eq!(local.trade.caravans_in_transit, 0);
    assert_eq!(response["state"]["observations"]["2"]["turn"], 1);
}

#[test]
fn invalid_envelopes_do_not_advance_the_turn_or_queue_decisions() {
    let mut simulation = simulation();
    let invalid_requests = [
        (2, 0, vec![1], TurnContractError::UnsupportedVersion(2)),
        (
            1,
            2,
            vec![1],
            TurnContractError::TurnMismatch {
                expected: 0,
                received: 2,
            },
        ),
        (
            1,
            0,
            vec![1, 3],
            TurnContractError::UnknownSettlement(SettlementId(3)),
        ),
        (
            1,
            0,
            vec![1, 1],
            TurnContractError::DuplicateSettlement(SettlementId(1)),
        ),
    ];
    for (version, turn, settlements, error) in invalid_requests {
        let request = TurnRequestV1 {
            version,
            turn,
            decisions: settlements
                .into_iter()
                .map(|id| {
                    SettlementDecision::new(
                        SettlementId(id),
                        vec![SettlementAction::ClearMarketOffers],
                    )
                })
                .collect(),
        };
        assert_eq!(step(&mut simulation, 1, request).unwrap_err(), error);
        assert_eq!(simulation.current_turn(), 0);
    }

    let no_actions = serde_json::from_value(json!({"version": 1, "turn": 0})).unwrap();
    assert!(
        step(&mut simulation, 1, no_actions)
            .unwrap()
            .decisions
            .is_empty()
    );
    assert_eq!(simulation.current_turn(), 1);
    let request = TurnRequestV1 {
        version: TURN_CONTRACT_VERSION,
        turn: 1,
        decisions: vec![],
    };
    assert_eq!(
        step(&mut simulation, 1, request).unwrap_err(),
        TurnContractError::EpisodeEnded {
            turn: 1,
            turn_limit: 1,
        },
    );
    assert_eq!(simulation.current_turn(), 1);
}
