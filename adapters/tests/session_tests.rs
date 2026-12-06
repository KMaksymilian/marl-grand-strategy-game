//! The running game behind the window: snapshots of the world, the event
//! log, turns with agents and the turn thread.
use adapters::session::agents::{Agents, LineAgents};
use adapters::session::runner::{TurnRunner, Update, play_turn};
use adapters::session::snapshot::WorldSnapshot;
use simulation_core::application::turn_contract::{TurnRequest, TurnState};
use simulation_core::economy::MATERIAL_UNITS_PER_DISPLAY_UNIT;
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::military::UnitTypeId;
use simulation_core::nation::diplomacy::Relation;
use simulation_core::settlement::Settlement;
use simulation_core::simulation::{
    ActionOutcome, NationAction, NationDecision, SettlementAction, SettlementDecision, Simulation,
};
use simulation_core::world::{Map, Province, World, terrain::area::Area};
use std::io::Cursor;
use std::sync::Arc;
use std::time::{Duration, Instant};

const A: SettlementId = SettlementId(1);
const B: SettlementId = SettlementId(2);
const C: SettlementId = SettlementId(3);
const FIRST: NationId = NationId(0);
const SECOND: NationId = NationId(1);

fn units(display: u32) -> u32 {
    display * MATERIAL_UNITS_PER_DISPLAY_UNIT
}

/// Provinces 10 | 20 | 30 in a row: A and B form nation 0, C nation 1.
fn simulation() -> Simulation {
    let mut world = World::new(
        Map::new(3, 1, vec![Area::new(0.5, 0.5); 3], vec![10, 20, 30]),
        [10, 20, 30].into_iter().map(Province::new).collect(),
    );
    world.set_national_stock_capacity_per_settlement(units(500));
    world
        .add_settlement(10, Settlement::new(A, units(100), 5_000, Arc::default()))
        .unwrap();
    world
        .add_settlement_to_nation(
            FIRST,
            20,
            Settlement::new(B, units(100), 1_000, Arc::default()),
        )
        .unwrap();
    world
        .add_settlement(30, Settlement::new(C, units(100), 1_000, Arc::default()))
        .unwrap();
    world.deposit_nation_gold(FIRST, 10_000).unwrap();
    let grain = world.resource_catalog().resolve("grain").unwrap();
    world
        .deposit_nation_resource(FIRST, grain, units(500))
        .unwrap();
    Simulation::new(world).unwrap()
}

fn nation_turn(simulation: &mut Simulation, actions: Vec<NationAction>) {
    simulation
        .queue_nation_decision(NationDecision::new(FIRST, actions))
        .unwrap();
}

#[test]
fn a_snapshot_shows_who_owns_what_armies_relations_and_the_turns_events() {
    let mut simulation = simulation();
    let start = WorldSnapshot::capture(simulation.world(), 0, None);
    assert_eq!(start.turn, 0);
    assert_eq!(start.settlements.len(), 3);
    assert_eq!(start.nations.len(), 2);
    assert_eq!(start.nations[&FIRST].settlements, vec![A, B]);
    assert_eq!(start.nations[&FIRST].population, 6_000);
    assert_eq!(start.province_owner(20), Some(FIRST));
    assert_eq!(start.province_owner(30), Some(SECOND));
    assert_eq!(start.settlements[&C].province, 30);
    assert!(start.relations.is_empty() && start.events.is_empty());

    nation_turn(
        &mut simulation,
        vec![NationAction::RecruitUnits {
            settlement_id: A,
            unit: UnitTypeId::new("levy").unwrap(),
            units: 2,
        }],
    );
    simulation.step().unwrap();
    let report = simulation.step().unwrap();
    let snapshot =
        WorldSnapshot::capture(simulation.world(), simulation.current_turn(), Some(&report));
    assert_eq!(snapshot.turn, 2);
    assert_eq!(snapshot.armies.len(), 1);
    let army = &snapshot.armies[0];
    assert_eq!(
        (army.nation, army.province, army.soldiers),
        (FIRST, 10, 100)
    );
    assert_eq!(army.units.len(), 2);
    assert_eq!(army.units[0].unit, "levy");
    assert!(
        snapshot
            .events
            .contains(&"Nation 0: 1 recruitment(s) finished".to_owned())
    );

    nation_turn(
        &mut simulation,
        vec![NationAction::DeclareWar { target: SECOND }],
    );
    let report = simulation.step().unwrap();
    let snapshot =
        WorldSnapshot::capture(simulation.world(), simulation.current_turn(), Some(&report));
    let war = Relation::War { aggressor: FIRST };
    assert_eq!(snapshot.relation(FIRST, SECOND), war);
    assert_eq!(snapshot.relation(SECOND, FIRST), war);
    assert_eq!(
        snapshot.events,
        vec!["Nation 0 declared war on nation 1".to_owned()]
    );

    // The army marches into the enemy's province and fights there.
    nation_turn(
        &mut simulation,
        vec![NationAction::MoveArmy {
            army_id: army.id,
            province_id: 30,
        }],
    );
    let mut battles = Vec::new();
    for _ in 0..4 {
        let report = simulation.step().unwrap();
        let snapshot =
            WorldSnapshot::capture(simulation.world(), simulation.current_turn(), Some(&report));
        if !snapshot.battles.is_empty() {
            battles = snapshot.battles.clone();
            assert!(
                snapshot
                    .events
                    .iter()
                    .any(|event| event.starts_with("Battle for settlement 3 (province 30)")),
                "{:?}",
                snapshot.events
            );
            break;
        }
    }
    assert_eq!(battles, vec![30]);
}

/// Agents that check what they receive and answer with a fixed request.
struct FixedAgents {
    reply: TurnRequest,
    states_seen: usize,
}

impl Agents for FixedAgents {
    fn label(&self) -> &str {
        "fixed"
    }

    fn decide(&mut self, state: &TurnState) -> Result<TurnRequest, String> {
        assert_eq!(state.settlement_observations.len(), 3);
        assert_eq!(state.nation_observations.len(), 2);
        assert!(
            state
                .settlement_observations
                .values()
                .all(|observation| observation.territory.is_empty()),
            "territory tiles are not sent"
        );
        self.states_seen += 1;
        Ok(self.reply.clone())
    }
}

fn request(turn: u64, settlement_decisions: Vec<SettlementDecision>) -> TurnRequest {
    TurnRequest {
        turn,
        nation_decisions: Vec::new(),
        settlement_decisions,
    }
}

#[test]
fn a_turn_applies_the_agents_decisions_and_notes_the_ones_refused() {
    let mut simulation = simulation();
    let mut agents = FixedAgents {
        reply: request(
            0,
            vec![
                SettlementDecision::new(A, vec![SettlementAction::ClearMarketOffers]),
                SettlementDecision::new(
                    SettlementId(99),
                    vec![SettlementAction::ClearMarketOffers],
                ),
            ],
        ),
        states_seen: 0,
    };
    let (report, notes) = play_turn(&mut simulation, Some(&mut agents), None).unwrap();
    assert_eq!(agents.states_seen, 1);
    assert_eq!(simulation.current_turn(), 1);
    assert_eq!(report.decisions.len(), 1);
    assert_eq!(report.decisions[0].settlement_id, A);
    assert!(matches!(
        report.decisions[0].results[0].outcome,
        ActionOutcome::Applied { .. }
    ));
    assert_eq!(notes.len(), 1);
    assert!(
        notes[0].starts_with("Decision of settlement 99 refused"),
        "{notes:?}"
    );

    // An answer for another turn is not played.
    agents.reply = request(0, Vec::new());
    assert!(play_turn(&mut simulation, Some(&mut agents), None).is_err());
    assert_eq!(simulation.current_turn(), 1);

    // The agents decide for nations too.
    agents.reply = TurnRequest {
        nation_decisions: vec![NationDecision::new(
            FIRST,
            vec![NationAction::DeclareWar { target: SECOND }],
        )],
        ..request(1, Vec::new())
    };
    let (_, notes) = play_turn(&mut simulation, Some(&mut agents), None).unwrap();
    assert!(notes.is_empty(), "{notes:?}");
    assert_eq!(
        simulation.world().diplomacy().relation(FIRST, SECOND),
        Relation::War { aggressor: FIRST }
    );

    // Without agents the world just advances.
    let (report, notes) = play_turn(&mut simulation, None, None).unwrap();
    assert_eq!((report.turn, notes.len()), (3, 0));
}

#[test]
fn line_agents_send_one_state_per_line_and_read_one_reply() {
    let simulation = simulation();
    let state = simulation_core::application::turn_contract::observe(&simulation, 10);
    let reply = r#"{"turn":0,"nation_decisions":[],"settlement_decisions":[{"settlement_id":1,"actions":[{"type":"clear_market_offers"}]}]}"#;
    let mut sent = Vec::new();
    let mut agents = LineAgents::new("test", &mut sent, Cursor::new(format!("{reply}\n")));
    let request = agents.decide(&state).unwrap();
    assert_eq!(request.settlement_decisions[0].settlement_id, A);
    // The connection is now closed.
    assert_eq!(
        agents.decide(&state),
        Err("the agents closed the connection".to_owned())
    );
    let lines: Vec<_> = String::from_utf8(sent)
        .unwrap()
        .lines()
        .map(str::to_owned)
        .collect();
    assert_eq!(lines.len(), 2);
    let first: serde_json::Value = serde_json::from_str(&lines[0]).unwrap();
    assert_eq!(first["turn"], 0);
    assert_eq!(
        first["settlement_observations"].as_object().unwrap().len(),
        3
    );

    let mut failing = LineAgents::new(
        "test",
        Vec::new(),
        Cursor::new("{\"error\":\"boom\"}\nnot json\n"),
    );
    assert_eq!(
        failing.decide(&state),
        Err("the agents failed: boom".to_owned())
    );
    assert!(
        failing
            .decide(&state)
            .unwrap_err()
            .starts_with("invalid reply")
    );
}

fn wait(runner: &mut TurnRunner) -> Update {
    let deadline = Instant::now() + Duration::from_secs(20);
    loop {
        if let Some(update) = runner.poll() {
            return update;
        }
        assert!(Instant::now() < deadline, "no update from the turn thread");
        std::thread::sleep(Duration::from_millis(5));
    }
}

#[test]
fn the_turn_thread_plays_one_turn_per_request_and_can_drop_failing_agents() {
    let (mut runner, start) = TurnRunner::start(simulation(), None, None);
    assert_eq!(start.turn, 0);
    assert_eq!(runner.agents(), None);
    assert!(runner.request_turn());
    assert!(runner.is_busy());
    assert!(!runner.request_turn(), "one turn at a time");
    let Update::Turn(snapshot) = wait(&mut runner) else {
        panic!("expected a turn");
    };
    assert_eq!(snapshot.turn, 1);
    assert!(!runner.is_busy());

    // Agents answering for a past turn make every turn fail until dropped.
    let agents = FixedAgents {
        reply: request(0, Vec::new()),
        states_seen: 0,
    };
    let (mut runner, _) = TurnRunner::start(simulation(), Some(Box::new(agents)), None);
    assert_eq!(runner.agents(), Some("fixed"));
    runner.request_turn();
    assert!(matches!(wait(&mut runner), Update::Turn(_)));
    runner.request_turn();
    assert!(matches!(wait(&mut runner), Update::Failed(_)));
    runner.disconnect_agents();
    assert!(matches!(wait(&mut runner), Update::AgentsDisconnected));
    assert_eq!(runner.agents(), None);
    runner.request_turn();
    let Update::Turn(snapshot) = wait(&mut runner) else {
        panic!("expected a turn");
    };
    assert_eq!(snapshot.turn, 2);
}

#[test]
fn a_snapshot_places_buildings_and_constructions_on_their_tiles() {
    use simulation_core::application::scenario::Scenario;
    let path =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
    let scenario = Scenario::load(path).unwrap();
    let simulation = &scenario.simulation;
    let snapshot = WorldSnapshot::capture(simulation.world(), 0, None);
    let farm = &snapshot.settlements[&SettlementId(0)];
    assert_eq!(farm.buildings.len(), 1);
    let plantation = &farm.buildings[0];
    assert_eq!(
        plantation.position,
        simulation_core::world::Position { x: 1, y: 0 }
    );
    assert_eq!(plantation.tier, 1);
    assert!(farm.constructions.is_empty());
    let bakery = &snapshot.settlements[&SettlementId(1)].buildings[0];
    assert_eq!(
        bakery.position,
        simulation_core::world::Position { x: 4, y: 0 }
    );
    assert!(bakery.tier >= 2, "{bakery:?}");
}
