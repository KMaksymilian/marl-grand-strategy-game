//! Conditional local economy, given a packet of own actions and unchanged
//! public policy. Neither the global turn nor caravan movement runs here.
mod plan;
use self::plan::Plan;
use super::observation::{ResourceAmounts, ResourceTotals};
use crate::application::commands::settlement::SettlementAction;
use crate::buildings::productivity::OutputFactors;
use crate::economy::{ResourceType, allocation::AllocationRecipient};
use crate::ids::{BuildingId, SettlementId};
use crate::settlement::{AllocatedTurn, Settlement, turn_report::InventoryLossStage};
use crate::spatial::ConstructionSpace;
use crate::world::{
    World, WorldError, pathfinding::path_finder::PathFinder,
    settlement_environment::MapSettlementEnvironment,
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EconomicForecast {
    pub version: u8,
    pub unchanged_policy: bool,
    pub includes_external_events: bool,
    pub resources: BTreeMap<ResourceType, ResourceForecast>,
    pub buildings: BTreeMap<BuildingId, BuildingForecast>,
    pub summary: Summary,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Summary {
    pub workforce: u32,
    pub available_workers: u64,
    pub planned_workers: u64,
    pub gold: u64,
    pub capacity: u32,
    pub expected_end_capacity: u32,
    pub expected_stored_total: u64,
    pub missing_capacity: u64,
    pub expected_loss: u64,
    pub expected_utilization: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ResourceForecast {
    pub current_stock: u32,
    pub available_stock: u32,
    pub potential_output: u64,
    pub planned_output: u64,
    pub feasible_output: u64,
    pub expected_accepted_output: u64,
    pub expected_population_consumption: u64,
    pub expected_production_consumption: u64,
    pub expected_project_consumption: u64,
    pub expected_production_tax: u64,
    pub known_incoming_deliveries: u64,
    pub expected_loss: u64,
    pub expected_balance: i64,
    pub expected_end_stock: u64,
    pub expected_shortage: u64,
    pub expected_surplus: u64,
    pub expected_unmet_needs: u64,
    pub estimated_turns_of_supply: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BuildingForecast {
    pub active: bool,
    pub current_recipe: Option<String>,
    pub planned_recipe: Option<String>,
    pub current_workers: u32,
    pub planned_workers: u32,
    pub allocated_workers: u32,
    pub max_workers: u32,
    pub required_inputs: ResourceAmounts,
    pub available_inputs: ResourceAmounts,
    pub location_productivity: f64,
    pub site_valid: bool,
    pub potential_output: ResourceTotals,
    pub planned_output: ResourceTotals,
    pub feasible_output: ResourceTotals,
}

#[derive(Debug, Serialize)]
pub struct Projection {
    pub economic_forecast: EconomicForecast,
    pub rejected: Vec<usize>,
    pub variants: Vec<Option<EconomicForecast>>,
}

pub fn forecast(
    world: &World,
    id: SettlementId,
    actions: &[SettlementAction],
    variants: &[SettlementAction],
) -> Result<Projection, WorldError> {
    let source = world
        .settlement(id)
        .ok_or(WorldError::MissingSettlement(id))?;
    let province = world
        .settlement_province(id)
        .ok_or(WorldError::MissingSettlement(id))?;
    let (nation_id, status, rate) = world.settlement_tax_policy(id)?;
    let (_, rate_for) = world.production_tax_rates(nation_id, status.effective_rate(rate));
    let mut plan = Plan::new(world, source);
    let rejected = actions
        .iter()
        .enumerate()
        .filter_map(|(i, a)| (!plan.apply(world, i, a)).then_some(i))
        .collect();
    let mut finder = PathFinder::new(world.map().width, world.map().height);
    let mut evaluate = |candidate| {
        evaluate(
            world,
            source,
            candidate,
            province,
            &rate_for,
            &mut finder,
        )
    };
    let variants = variants
        .iter()
        .map(|action| {
            let mut candidate = plan.clone();
            candidate
                .apply(world, actions.len(), action)
                .then(|| evaluate(candidate))
        })
        .collect();
    Ok(Projection {
        economic_forecast: evaluate(plan),
        rejected,
        variants,
    })
}

fn building_forecasts(
    source: &Settlement,
    actor: &Settlement,
    allocated: &AllocatedTurn,
    env: &impl ConstructionSpace,
    output_factors: &OutputFactors,
) -> BTreeMap<BuildingId, BuildingForecast> {
    actor
        .buildings()
        .map(|building| {
            let id = building.instance_id();
            let original = source
                .buildings()
                .find(|b| b.instance_id() == id)
                .expect("construction completes after production");
            let site = env
                .evaluate_site(
                    building.position(),
                    building.definition().site_requirements(),
                )
                .ok();
            let grants = allocated
                .allocations
                .get(&AllocationRecipient::Building(id))
                .cloned()
                .unwrap_or_default();
            let demand = building.calculate_demand();
            let output = |mut b: crate::buildings::Building, materials: &_| -> ResourceTotals {
                let Some(site) = site else {
                    return ResourceTotals::new();
                };
                b.produce_from_grants(
                    Some(materials),
                    site,
                    actor.production_strategies(),
                    output_factors,
                )
                .produced
                .into_iter()
                .collect()
            };
            let mut full = building.clone();
            full.set_target_load(1.0).expect("valid load");
            let potential_output = output(full.clone(), &full.calculate_demand());
            let planned_output = output(building.clone(), &demand);
            let feasible_output = output(building.clone(), &grants);
            let mut available_inputs: ResourceAmounts = grants.into_iter().collect();
            let allocated_workers = available_inputs
                .remove(&ResourceType::Labour)
                .unwrap_or_default();
            let mut required_inputs: ResourceAmounts = demand.into_iter().collect();
            required_inputs.remove(&ResourceType::Labour);
            (
                id,
                BuildingForecast {
                    active: building.is_active(),
                    current_recipe: original.selected_recipe_id().map(String::from),
                    planned_recipe: building.selected_recipe_id().map(String::from),
                    current_workers: original.current_workers(),
                    planned_workers: building.requested_workers(),
                    allocated_workers,
                    max_workers: building.definition().max_workers(),
                    required_inputs,
                    available_inputs,
                    location_productivity: building.location_productivity(),
                    site_valid: site.is_some(),
                    potential_output,
                    planned_output,
                    feasible_output,
                },
            )
        })
        .collect()
}

fn evaluate(
    world: &World,
    source: &Settlement,
    plan: Plan,
    province: usize,
    rate_for: &impl Fn(&ResourceType) -> f32,
    finder: &mut PathFinder,
) -> EconomicForecast {
    let Plan {
        mut actor,
        mut territory,
        ..
    } = plan;
    let capacity = actor.inventory().capacity();
    let opening = actor.inventory().resources().clone();
    actor.set_food_ration(world.food_ration(actor.id()));
    let needs = actor.needs_per_turn();
    let workforce = actor.population();
    let mut env =
        MapSettlementEnvironment::new(world.map(), finder, &mut territory).with_province(province);
    let prepared = actor.prepare_turn(
        &mut env,
        &mut [],
        world.completed_turn().saturating_add(1),
        province,
        &Default::default(),
    );
    let gold = actor.gold();
    let available = actor.inventory().resources().clone();
    let mut project_need = ResourceTotals::new();
    for project in actor.active_projects() {
        for (resource, amount) in project.as_demand_request().demand {
            *project_need.entry(resource).or_default() += u64::from(amount);
        }
    }
    let allocated = actor.allocate_turn(prepared);
    let output_factors = world.output_factors(actor.id());
    let buildings = building_forecasts(source, &actor, &allocated, &env, &output_factors);
    let planned_workers = buildings
        .values()
        .map(|b| u64::from(b.planned_workers))
        .sum();
    let granted: u64 = allocated
        .allocations
        .values()
        .filter_map(|m| m.get(&ResourceType::Labour))
        .map(|&v| u64::from(v))
        .sum();
    let consumed = actor.consume_turn(allocated);
    actor.progress_construction(&consumed);
    let mut produced = actor.produce_turn(consumed, &output_factors);
    produced.levy_production_tax(rate_for);
    let report = actor.finish_turn(produced, &mut env);
    let inventory = &report.inventory;
    let resources = world
        .resource_catalog()
        .materials()
        .iter()
        .map(|r| {
            let amount = |m: &ResourceTotals| m.get(r).copied().unwrap_or(0);
            let total = |field: fn(&BuildingForecast) -> &ResourceTotals| {
                buildings
                    .values()
                    .fold(0u64, |sum, b| sum.saturating_add(amount(field(b))))
            };
            let current_stock = opening.get(r).copied().unwrap_or_default();
            let available_stock = available.get(r).copied().unwrap_or_default();
            let feasible_output = amount(&inventory.produced);
            let expected_production_tax = amount(&inventory.taxed);
            let expected_loss = inventory
                .losses
                .iter()
                .filter(|l| &l.resource == r)
                .map(|l| l.amount)
                .sum();
            // Non-production returns are admitted separately. For fungible pooled
            // receipts, assign losses to new output first (lower bound).
            let pooled_loss: u64 = inventory
                .losses
                .iter()
                .filter(|l| &l.resource == r && l.stage != InventoryLossStage::Returns)
                .map(|l| l.amount)
                .sum();
            let expected_accepted_output =
                (feasible_output - expected_production_tax).saturating_sub(pooled_loss);
            let expected_end_stock = amount(&inventory.closing_stock);
            let expected_balance = expected_end_stock as i64 - i64::from(current_stock);
            let expected_population_consumption = amount(&inventory.population_consumed);
            let expected_production_consumption = amount(&inventory.production_consumed);
            let expected_project_consumption = amount(&inventory.project_consumed);
            let population_need = u64::from(needs.get(r).copied().unwrap_or_default());
            let expected_unmet_needs =
                population_need.saturating_sub(expected_population_consumption);
            let demand = population_need
                + amount(&project_need)
                + buildings
                    .values()
                    .filter(|b| b.site_valid)
                    .map(|b| u64::from(b.required_inputs.get(r).copied().unwrap_or_default()))
                    .sum::<u64>();
            let expected_shortage = demand.saturating_sub(u64::from(available_stock));
            let expected_surplus = expected_end_stock.saturating_sub(demand);
            let estimated_turns_of_supply =
                (demand > 0).then(|| f64::from(available_stock) / demand as f64);
            let known_incoming_deliveries = report
                .trade
                .caravans_returned
                .iter()
                .map(|c| amount(&c.cargo))
                .sum();
            (
                r.clone(),
                ResourceForecast {
                    current_stock,
                    available_stock,
                    potential_output: total(|b| &b.potential_output),
                    planned_output: total(|b| &b.planned_output),
                    feasible_output,
                    expected_accepted_output,
                    expected_population_consumption,
                    expected_production_consumption,
                    expected_project_consumption,
                    expected_production_tax,
                    known_incoming_deliveries,
                    expected_loss,
                    expected_balance,
                    expected_end_stock,
                    expected_shortage,
                    expected_surplus,
                    expected_unmet_needs,
                    estimated_turns_of_supply,
                },
            )
        })
        .collect();
    let expected_stored_total = actor.inventory().total_amount();
    let expected_loss = inventory.losses.iter().map(|l| l.amount).sum();
    let missing_capacity = expected_stored_total
        .saturating_add(expected_loss)
        .saturating_sub(u64::from(capacity));
    let expected_utilization =
        (capacity != 0).then(|| expected_stored_total as f64 / f64::from(capacity));
    EconomicForecast {
        version: 1,
        unchanged_policy: true,
        includes_external_events: false,
        resources,
        buildings,
        summary: Summary {
            workforce,
            available_workers: u64::from(workforce).saturating_sub(granted),
            planned_workers,
            gold,
            capacity,
            expected_end_capacity: actor.inventory().capacity(),
            expected_stored_total,
            missing_capacity,
            expected_loss,
            expected_utilization,
        },
    }
}
