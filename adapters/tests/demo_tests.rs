//! The demo world of the viewer: its script really produces what the map
//! modes and markers are there to show.
use adapters::session::demo;
use adapters::session::runner::{NationScript, play_turn};
use adapters::session::snapshot::WorldSnapshot;
use simulation_core::ids::SettlementId;
use simulation_core::nation::diplomacy::Relation;
use std::path::Path;

#[test]
fn the_demo_shows_alliances_trade_embargo_war_conquest_and_truce() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join(demo::DEMO_SCENARIO);
    let (mut simulation, mut script) = demo::load(&path).unwrap();
    let mut snapshots = vec![WorldSnapshot::capture(simulation.world(), 0, None)];
    for _ in 0..16 {
        let script: &mut (dyn NationScript + 'static) = &mut script;
        let (report, notes) = play_turn(&mut simulation, None, Some(script)).unwrap();
        let mut snapshot =
            WorldSnapshot::capture(simulation.world(), simulation.current_turn(), Some(&report));
        snapshot.events.extend(notes);
        snapshots.push(snapshot);
    }
    let start = &snapshots[0];
    assert_eq!(start.settlements.len(), 6);
    assert!(
        start
            .settlements
            .values()
            .all(|settlement| !settlement.buildings.is_empty())
    );
    let seen = |wanted: fn(&Relation) -> bool| {
        snapshots
            .iter()
            .any(|snapshot| snapshot.relations.values().any(wanted))
    };
    assert!(seen(|relation| matches!(relation, Relation::Alliance)));
    assert!(seen(|relation| matches!(
        relation,
        Relation::TradeAgreement
    )));
    assert!(seen(|relation| matches!(
        relation,
        Relation::Embargo { .. }
    )));
    assert!(seen(|relation| matches!(relation, Relation::War { .. })));
    assert!(seen(|relation| matches!(relation, Relation::Truce { .. })));
    // A caravan is seen on the road, away from every settlement's centre.
    assert!(snapshots.iter().any(|snapshot| {
        snapshot.caravans.iter().any(|caravan| {
            snapshot.settlements.values().all(|settlement| {
                let capital = settlement.capital;
                (capital.x as usize, capital.y as usize) != (caravan.position.0, caravan.position.1)
            })
        })
    }));
    assert!(snapshots.iter().any(|snapshot| snapshot.battles == vec![4]));
    // The log tells what the nations decided: the levies and the march.
    let events: Vec<_> = snapshots
        .iter()
        .flat_map(|snapshot| &snapshot.events)
        .collect();
    for decided in ["UnitsRecruited", "ArmyMarchOrdered"] {
        assert!(
            events
                .iter()
                .any(|event| event.starts_with("Nation 3: ") && event.contains(decided)),
            "{events:?}"
        );
    }
    // Nation 3 conquers settlement 4: one nation of two settlements.
    let end = snapshots.last().unwrap();
    let conqueror = start.settlements[&SettlementId(3)].nation;
    assert_eq!(end.settlements[&SettlementId(4)].nation, conqueror);
    assert_eq!(end.nations[&conqueror.unwrap()].settlements.len(), 2);
}
