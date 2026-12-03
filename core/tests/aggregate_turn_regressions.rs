mod common;

use common::material;
use simulation_core::economy::MATERIAL_UNITS_PER_DISPLAY_UNIT;
use simulation_core::ids::{NationId, SettlementId};
use simulation_core::military::{BattleSide, MarchOutcome, UnitTypeId};
use simulation_core::nation::taxation::TaxStatus;
use simulation_core::settlement::Settlement;
use simulation_core::simulation::{
    NationAction, NationActionEffect, NationActionOutcome, NationDecision, Simulation,
};
use simulation_core::world::{Map, Province, World, terrain::area::Area};
use std::sync::Arc;

const HOME: SettlementId = SettlementId(1);
const TARGET: SettlementId = SettlementId(2);
const ATTACKER: NationId = NationId(0);
const DEFENDER: NationId = NationId(1);
const HOME_PROVINCE: usize = 10;
const TARGET_PROVINCE: usize = 20;

fn units(display: u32) -> u32 {
    display * MATERIAL_UNITS_PER_DISPLAY_UNIT
}

#[test]
fn recruitment_upkeep_and_conquest_reconcile_across_global_turns() {
    let mut world = World::new(
        Map::new(
            2,
            1,
            vec![Area::new(0.5, 0.5); 2],
            vec![HOME_PROVINCE, TARGET_PROVINCE],
        ),
        vec![Province::new(HOME_PROVINCE), Province::new(TARGET_PROVINCE)],
    );
    world.set_national_stock_capacity_per_settlement(units(3_000));
    world
        .add_settlement(
            HOME_PROVINCE,
            Settlement::new(HOME, units(100), 5_000, Arc::default()),
        )
        .unwrap();
    world
        .add_settlement(
            TARGET_PROVINCE,
            Settlement::new(TARGET, units(100), 1_000, Arc::default()),
        )
        .unwrap();
    world.deposit_nation_gold(ATTACKER, 2_000).unwrap();
    for (resource, amount) in [("grain", 2_000), ("bronze", 110), ("planks", 110)] {
        world
            .deposit_nation_resource(ATTACKER, material(resource), units(amount))
            .unwrap();
    }

    let mut simulation = Simulation::new(world).unwrap();
    simulation
        .queue_nation_decision(NationDecision::new(
            ATTACKER,
            vec![NationAction::RecruitUnits {
                settlement_id: HOME,
                unit: UnitTypeId::new("spearmen").unwrap(),
                units: 4,
            }],
        ))
        .unwrap();
    let recruitment = simulation.step().unwrap();
    assert!(matches!(
        recruitment.nation_decisions[0].results[0].outcome,
        NationActionOutcome::Applied {
            effect: NationActionEffect::UnitsRecruited {
                soldiers: 200,
                ready_in_turns: 2,
                ..
            }
        }
    ));
    let national = &recruitment.nations[&ATTACKER];
    assert_eq!(simulation.observe(HOME).unwrap().population, 4_800);
    for resource in ["bronze", "planks"] {
        assert_eq!(national.closing_stock[&material(resource)], units(10));
    }
    assert!(national.military.recruits_joined.is_empty());
    assert_eq!(national.military.upkeep.soldiers, 0);

    let ready = simulation.step().unwrap();
    let national = &ready.nations[&ATTACKER];
    let [joined] = national.military.recruits_joined.as_slice() else {
        panic!("expected four spearmen to join one army");
    };
    let army = joined.army_id;
    assert_eq!((joined.units, joined.settlement_id), (4, HOME));
    assert_eq!(national.military.upkeep.soldiers, 0);
    let grain = material("grain");
    let mut treasury = national.closing_treasury;
    let mut stock = u64::from(national.closing_stock[&grain]);
    let mut defender_population = 1_000;

    simulation
        .queue_nation_decision(NationDecision::new(
            ATTACKER,
            vec![
                NationAction::DeclareWar { target: DEFENDER },
                NationAction::MoveArmy {
                    army_id: army,
                    province_id: TARGET_PROVINCE,
                },
            ],
        ))
        .unwrap();
    for battle_number in 1..=4 {
        let report = simulation.step().unwrap();
        let national = &report.nations[&ATTACKER];
        let upkeep = &national.military.upkeep;
        if battle_number == 1 {
            assert_eq!(upkeep.soldiers, 200);
            assert_eq!(
                national.military.marches[0].outcome,
                MarchOutcome::Attacking
            );
        }
        assert!(upkeep.fully_supplied);
        assert_eq!(upkeep.gold_paid, u64::from(upkeep.soldiers));
        assert_eq!(upkeep.food_paid, u64::from(units(upkeep.soldiers)));
        treasury -= upkeep.gold_paid;
        stock -= upkeep.food_paid;
        assert_eq!(national.closing_treasury, treasury);
        assert_eq!(u64::from(national.closing_stock[&grain]), stock);

        let [battle] = national.military.battles.as_slice() else {
            panic!("expected one battle per siege turn");
        };
        assert_eq!(battle.settlement_id, TARGET);
        assert_eq!(battle.winner, BattleSide::Attackers);
        defender_population -= battle.defender_losses;
        assert_eq!(
            simulation.observe(TARGET).unwrap().population,
            defender_population
        );

        let captured = battle_number == 4;
        let owner = if captured { ATTACKER } else { DEFENDER };
        let tax_status = if captured {
            TaxStatus::FreshlyConquered
        } else {
            TaxStatus::UnderAttack
        };
        assert_eq!(battle.conquered_by, captured.then_some(ATTACKER));
        assert_eq!(simulation.world().settlement_owner(TARGET), Some(owner));
        assert_eq!(
            simulation.world().province_owner(TARGET_PROVINCE).unwrap(),
            Some(owner)
        );
        assert_eq!(
            report.nations[&owner].taxes.settlements[&TARGET].status,
            tax_status
        );
    }
    assert_eq!(
        simulation
            .observe_nation(ATTACKER)
            .unwrap()
            .settlements
            .len(),
        2
    );
}
