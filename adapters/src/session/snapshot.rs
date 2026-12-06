//! What the view shows of the world after a turn: a complete, god's-eye copy
//! of the state it draws, so that the simulation can keep running elsewhere.
use super::events;
use simulation_core::economy::MATERIAL_UNITS_PER_DISPLAY_UNIT;
use simulation_core::ids::{ArmyId, NationId, SettlementId};
use simulation_core::nation::diplomacy::Relation;
use simulation_core::settlement::projects::ProjectResult;
use simulation_core::simulation::SimulationTurnReport;
use simulation_core::trade::caravan::CaravanState;
use simulation_core::world::{Point, Position, World};
use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq)]
pub struct WorldSnapshot {
    /// Completed turns.
    pub turn: u64,
    pub nations: BTreeMap<NationId, NationView>,
    pub settlements: BTreeMap<SettlementId, SettlementView>,
    /// The settlement of every settled province.
    pub province_settlements: BTreeMap<usize, SettlementId>,
    /// Pairs of nations, lower ID first, whose relation is not neutral.
    pub relations: BTreeMap<(NationId, NationId), Relation>,
    pub armies: Vec<ArmyView>,
    pub caravans: Vec<CaravanView>,
    /// Provinces fought over in the last turn.
    pub battles: Vec<usize>,
    /// What happened in the last turn, in a readable form.
    pub events: Vec<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct NationView {
    pub id: NationId,
    pub capital: SettlementId,
    pub treasury: u64,
    pub tax_rate: f32,
    pub war_weariness: u8,
    pub settlements: Vec<SettlementId>,
    pub population: u64,
    /// Display units in the national stock.
    pub stock: u64,
    pub active_decrees: Vec<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct SettlementView {
    pub id: SettlementId,
    pub province: usize,
    pub nation: Option<NationId>,
    pub capital: Position,
    pub population: u32,
    pub gold: u64,
    pub happiness: Option<f64>,
    /// Share of the needs met in the last turn, 0–100.
    pub satisfaction: Option<f32>,
    pub missing_needs: Vec<String>,
    /// Display units stored and the warehouse capacity.
    pub stored: u64,
    pub capacity: u64,
    /// Stored materials in display units, largest first.
    pub stock: Vec<(String, u64)>,
    pub buildings: Vec<BuildingView>,
    /// Buildings under construction.
    pub constructions: Vec<ConstructionView>,
    /// Active projects, upgrades included.
    pub projects: usize,
    pub under_attack: bool,
    pub garrison: u32,
}

#[derive(Debug, Clone, PartialEq)]
pub struct BuildingView {
    pub name: String,
    pub tier: u8,
    pub position: Position,
    pub workers: u32,
    pub active: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ConstructionView {
    pub name: String,
    pub tier: u8,
    pub position: Position,
    pub turns_left: u32,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ArmyView {
    pub id: ArmyId,
    pub nation: NationId,
    pub province: usize,
    pub destination: Option<usize>,
    pub soldiers: u32,
    pub units: Vec<UnitView>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct UnitView {
    pub unit: String,
    pub soldiers: u32,
    pub morale: u32,
}

#[derive(Debug, Clone, PartialEq)]
pub struct CaravanView {
    pub position: Point,
    pub sender: SettlementId,
    pub receiver: SettlementId,
    pub returning: bool,
}

fn display_units(amount: u64) -> u64 {
    amount / u64::from(MATERIAL_UNITS_PER_DISPLAY_UNIT)
}

impl WorldSnapshot {
    /// The state of `world` after `turn` completed turns, with the report of
    /// the turn that led to it.
    pub fn capture(world: &World, turn: u64, report: Option<&SimulationTurnReport>) -> Self {
        let resources = world.resource_catalog();
        let material_name = |resource: &simulation_core::economy::ResourceType| {
            resources.get(resource).map_or_else(
                || format!("{resource:?}"),
                |definition| definition.name().to_owned(),
            )
        };

        let province_settlements: BTreeMap<usize, SettlementId> = world
            .provinces()
            .iter()
            .filter_map(|province| {
                let id = province.id();
                Some((id, world.province_settlement(id).ok().flatten()?))
            })
            .collect();
        let province_of: BTreeMap<SettlementId, usize> = province_settlements
            .iter()
            .map(|(&province, &settlement)| (settlement, province))
            .collect();

        let settlements: BTreeMap<_, _> = world
            .settlements()
            .map(|settlement| {
                let id = settlement.id();
                let last = report.and_then(|report| report.settlements.get(&id));
                let mut stock: Vec<_> = settlement
                    .inventory()
                    .resources()
                    .iter()
                    .filter(|&(_, &amount)| amount > 0)
                    .map(|(resource, &amount)| {
                        (material_name(resource), display_units(u64::from(amount)))
                    })
                    .collect();
                stock.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
                let view = SettlementView {
                    id,
                    province: province_of.get(&id).copied().unwrap_or_default(),
                    nation: world.settlement_owner(id),
                    capital: settlement.capital().unwrap_or(Position { x: 0, y: 0 }),
                    population: settlement.population(),
                    gold: settlement.gold(),
                    happiness: world
                        .settlement_happiness(id)
                        .ok()
                        .flatten()
                        .map(|happiness| happiness.score()),
                    satisfaction: last.map(|last| last.consumption.satisfaction_percent),
                    missing_needs: last.map_or_else(Vec::new, |last| {
                        last.consumption
                            .missing_resources
                            .iter()
                            .map(material_name)
                            .collect()
                    }),
                    stored: display_units(settlement.inventory().total_amount()),
                    capacity: display_units(u64::from(settlement.inventory().capacity())),
                    stock,
                    buildings: settlement
                        .buildings()
                        .map(|building| BuildingView {
                            name: building.definition().name().to_owned(),
                            tier: building.definition().tier(),
                            position: building.position(),
                            workers: building.current_workers(),
                            active: building.is_active(),
                        })
                        .collect(),
                    constructions: settlement
                        .active_projects()
                        .iter()
                        .filter_map(|project| match project.result() {
                            ProjectResult::ConstructBuilding {
                                position,
                                definition,
                            } => Some(ConstructionView {
                                name: definition.name().to_owned(),
                                tier: definition.tier(),
                                position: *position,
                                turns_left: project.remaining_cost().turn_cost,
                            }),
                            _ => None,
                        })
                        .collect(),
                    projects: settlement.active_projects().len(),
                    under_attack: world.is_under_attack(id),
                    garrison: world
                        .armies()
                        .garrison(id)
                        .map_or(0, |garrison| garrison.soldiers),
                };
                (id, view)
            })
            .collect();

        let nations: BTreeMap<_, _> = world
            .nations()
            .iter()
            .map(|nation| {
                let id = nation.id();
                let members = world.nation_settlements(id).unwrap_or_default();
                let population = members
                    .iter()
                    .filter_map(|member| settlements.get(member))
                    .map(|settlement| u64::from(settlement.population))
                    .sum();
                let view = NationView {
                    id,
                    capital: nation.capital(),
                    treasury: nation.treasury(),
                    tax_rate: nation.tax_rate(),
                    war_weariness: nation.war_weariness(),
                    settlements: members,
                    population,
                    stock: display_units(nation.stock().total_amount()),
                    active_decrees: nation
                        .decrees()
                        .active()
                        .map(|decree| decree.to_string())
                        .collect(),
                };
                (id, view)
            })
            .collect();

        let ids: Vec<_> = nations.keys().copied().collect();
        let mut relations = BTreeMap::new();
        for (index, &a) in ids.iter().enumerate() {
            for &b in &ids[index + 1..] {
                let relation = world.diplomacy().relation(a, b);
                if relation != Relation::Neutral {
                    relations.insert((a, b), relation);
                }
            }
        }

        let armies = world
            .armies()
            .iter()
            .map(|army| ArmyView {
                id: army.id(),
                nation: army.nation(),
                province: army.province(),
                destination: army.destination(),
                soldiers: army.soldiers(),
                units: army
                    .units()
                    .iter()
                    .map(|unit| UnitView {
                        unit: unit.unit_type.to_string(),
                        soldiers: unit.soldiers,
                        morale: unit.morale,
                    })
                    .collect(),
            })
            .collect();

        let caravans = world
            .caravans()
            .iter()
            .map(|caravan| CaravanView {
                position: caravan.position(),
                sender: caravan.sender_id,
                receiver: caravan.receiver_id,
                returning: matches!(
                    caravan.state(),
                    CaravanState::TravelBack | CaravanState::Back
                ),
            })
            .collect();

        let mut battles: Vec<usize> = report
            .into_iter()
            .flat_map(|report| report.nations.values())
            .flat_map(|nation| nation.military.battles.iter())
            .map(|battle| battle.province_id)
            .collect();
        battles.sort_unstable();
        battles.dedup();

        Self {
            turn,
            nations,
            settlements,
            province_settlements,
            relations,
            armies,
            caravans,
            battles,
            events: report.map_or_else(Vec::new, events::describe),
        }
    }

    /// The relation between two nations; the same nation counts as neutral.
    pub fn relation(&self, a: NationId, b: NationId) -> Relation {
        let key = if a <= b { (a, b) } else { (b, a) };
        self.relations
            .get(&key)
            .copied()
            .unwrap_or(Relation::Neutral)
    }

    pub fn province_owner(&self, province: usize) -> Option<NationId> {
        let settlement = self.province_settlements.get(&province)?;
        self.settlements.get(settlement)?.nation
    }
}
