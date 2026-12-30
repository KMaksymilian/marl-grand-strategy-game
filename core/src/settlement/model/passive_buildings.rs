//! Completed building effects and settlement-wide building rules.
use super::economy::BuildingManager;
use super::projects::{Project, ProjectError, ProjectResult};
use super::{BuildingCommandError, Settlement};
use crate::buildings::definition::BuildingDefinition;
use crate::buildings::passive::{
    BuildingRuleError, BuildingUpgradeRule, PassiveBuildingEffects, TradeLimitBonuses,
};
use crate::ids::BuildingId;

impl Settlement {
    /// Completed buildings contribute base modifiers, plus any staffed modifiers.
    pub fn passive_building_effects(&self) -> PassiveBuildingEffects {
        let mut effects = PassiveBuildingEffects::default();
        for building in self.buildings() {
            for (stat, amount) in building
                .definition()
                .behaviors()
                .iter()
                .filter_map(|behavior| behavior.stat_modifier(building.current_workers()))
            {
                effects.apply(stat, amount);
            }
        }
        effects
    }

    pub fn trade_limit_bonuses(&self) -> TradeLimitBonuses {
        self.passive_building_effects().trade
    }

    pub fn monument_happiness_bonus(&self) -> u32 {
        self.passive_building_effects().happiness
    }

    pub fn fortification_defense_basis_points(&self) -> u32 {
        self.passive_building_effects().defense_basis_points
    }

    pub(super) fn refresh_warehouse_capacity(&mut self) {
        let bonus = self.passive_building_effects().warehouse_capacity;
        self.inventory_manager.apply_building_capacity(bonus);
    }

    pub(crate) fn validate_new_building_rules(
        &self,
        definition: &BuildingDefinition,
    ) -> Result<(), BuildingRuleError> {
        self.new_building_capacity(definition).map(|_| ())
    }

    pub(super) fn new_building_capacity(
        &self,
        definition: &BuildingDefinition,
    ) -> Result<Option<u32>, BuildingRuleError> {
        building_rule_capacity(
            &self.building_manager,
            self.active_projects(),
            definition,
            None,
        )
    }

    pub(crate) fn validate_building_upgrade_rules(
        &self,
        target: BuildingId,
        definition: &BuildingDefinition,
    ) -> Result<(), ProjectError> {
        if self.active_projects().iter().any(|project| {
            matches!(project.result(), ProjectResult::UpgradeBuilding { target_instance_id, .. } if *target_instance_id == target)
        }) {
            return Err(ProjectError::BuildingAlreadyUpgrading(target));
        }
        let current = self
            .building_manager
            .get(target)
            .ok_or(ProjectError::MissingBuilding(target))?;
        validate_building_rules(
            &self.building_manager,
            self.active_projects(),
            definition,
            Some(current),
        )
        .map_err(ProjectError::BuildingRule)
    }

    /// Turns a completed building into another type in place (a wall that
    /// loses a level); its upgrades in progress are cancelled.
    pub(crate) fn downgrade_building(
        &mut self,
        id: BuildingId,
        definition: std::sync::Arc<BuildingDefinition>,
    ) -> Result<(), BuildingCommandError> {
        if !self.building_manager.upgrade_building(id, definition) {
            return Err(BuildingCommandError::MissingBuilding(id));
        }
        self.project_manager.discard_upgrades_for(id);
        self.refresh_warehouse_capacity();
        Ok(())
    }

    pub(crate) fn remove_demolished_building(
        &mut self,
        id: BuildingId,
    ) -> Result<(), BuildingCommandError> {
        self.building_manager
            .remove(id)
            .ok_or(BuildingCommandError::MissingBuilding(id))?;
        self.project_manager.discard_upgrades_for(id);
        self.refresh_warehouse_capacity();
        Ok(())
    }
}

pub(super) fn validate_building_rules(
    buildings: &BuildingManager,
    projects: &[Project],
    definition: &BuildingDefinition,
    replacing: Option<&crate::buildings::Building>,
) -> Result<(), BuildingRuleError> {
    building_rule_capacity(buildings, projects, definition, replacing).map(|_| ())
}

fn building_rule_capacity(
    buildings: &BuildingManager,
    projects: &[Project],
    definition: &BuildingDefinition,
    replacing: Option<&crate::buildings::Building>,
) -> Result<Option<u32>, BuildingRuleError> {
    let rules = definition.passive_rules();
    match &rules.upgrade {
        BuildingUpgradeRule::ConstructionOnly if replacing.is_some() => {
            return Err(BuildingRuleError::ConstructionOnly {
                building_type: definition.id().to_owned(),
            });
        }
        BuildingUpgradeRule::From(previous_type)
            if replacing.is_none_or(|building| building.definition().id() != previous_type) =>
        {
            return Err(BuildingRuleError::UpgradeRequires {
                previous_type: previous_type.clone(),
            });
        }
        _ => {}
    }
    if let Some(limit) = &rules.limit {
        let built = buildings
            .buildings()
            .filter(|building| {
                replacing.is_none_or(|replaced| replaced.instance_id() != building.instance_id())
                    && in_group(building.definition(), &limit.group)
            })
            .count();
        let pending = projects
            .iter()
            .filter(|project| match project.result() {
                ProjectResult::ConstructBuilding { definition, .. } => {
                    in_group(definition, &limit.group)
                }
                ProjectResult::UpgradeBuilding {
                    target_instance_id,
                    new_definition,
                } => {
                    in_group(new_definition, &limit.group)
                        && !buildings
                            .get(*target_instance_id)
                            .is_some_and(|building| in_group(building.definition(), &limit.group))
                }
                ProjectResult::RecruitUnit { .. } => false,
            })
            .count();
        let used = built.saturating_add(pending);
        if used >= limit.maximum as usize {
            return Err(BuildingRuleError::LimitReached {
                group: limit.group.clone(),
                maximum: limit.maximum,
            });
        }
        return Ok(Some(limit.maximum - used as u32));
    }
    Ok(None)
}

fn in_group(definition: &BuildingDefinition, group: &str) -> bool {
    definition
        .passive_rules()
        .limit
        .as_ref()
        .is_some_and(|limit| limit.group == group)
}
