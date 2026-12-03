use simulation_core::application::scenario::Scenario;
use simulation_core::ids::SettlementId;
use std::path::Path;

#[test]
fn configured_scenario_has_a_repeatable_start_and_settles_a_delivery() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
    let mut scenario = Scenario::load(&path).unwrap();
    let repeated = Scenario::load(path).unwrap();
    assert_eq!(scenario.seed, repeated.seed);
    assert_eq!(scenario.turn_limit, 500);
    assert_eq!(scenario.simulation.current_turn(), 0);
    assert_eq!(
        serde_json::to_value(scenario.simulation.observe_all()).unwrap(),
        serde_json::to_value(repeated.simulation.observe_all()).unwrap(),
    );

    for decision in scenario.opening_decisions {
        scenario.simulation.queue_decision(decision).unwrap();
    }
    let buyer = SettlementId(1);
    let grain = scenario
        .simulation
        .world()
        .resource_catalog()
        .resolve("grain")
        .unwrap();
    let mut received = 0;
    for _ in 0..scenario.turn_limit {
        let report = scenario.simulation.step().unwrap();
        received += report.settlements[&buyer]
            .trade
            .received
            .get(&grain)
            .copied()
            .unwrap_or(0);
    }
    assert_eq!(scenario.simulation.current_turn(), 500);
    assert_eq!(received, 1000);
}

#[test]
fn configured_settlement_gold_is_deposited_when_the_scenario_loads() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
    let scenario = Scenario::load(path).unwrap();
    let world = scenario.simulation.world();
    assert_eq!(world.settlement(SettlementId(0)).unwrap().gold(), 0);
    assert_eq!(world.settlement(SettlementId(1)).unwrap().gold(), 5000);
}
