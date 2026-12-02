//! Project validation, rejection and completion effects on Settlement.
use super::Settlement;
use super::building_manager::BuildingManager;
use super::projects::{ProjectCompletion, ProjectError, ProjectOutcome, ProjectResult};
use crate::buildings::Building;
use crate::buildings::definition::ValidatedBuildingDefinition;
use crate::world::pathfinding::RouteCostQuery;

impl Settlement {
    pub(super) fn validate_project_definition(result: &ProjectResult) -> Result<(), ProjectError> {
        match result {
            ProjectResult::ConstructBuilding { definition, .. }
            | ProjectResult::UpgradeBuilding {
                new_definition: definition,
                ..
            } => definition
                .validate()
                .map_err(ProjectError::InvalidDefinition),
            ProjectResult::RecruitUnit { .. } => Err(ProjectError::UnsupportedRecruitment),
        }
    }

    pub(super) fn validate_project_target(
        result: &ProjectResult,
        buildings: &BuildingManager,
    ) -> Result<(), ProjectError> {
        if let ProjectResult::UpgradeBuilding {
            target_instance_id, ..
        } = result
            && !buildings.contains(*target_instance_id)
        {
            return Err(ProjectError::MissingBuilding(*target_instance_id));
        }
        Ok(())
    }

    pub(super) fn reject_invalid_projects(&mut self) -> Vec<ProjectOutcome> {
        let buildings = &self.building_manager;
        self.project_manager.reject_invalid(|result| {
            Self::validate_project_definition(result)?;
            Self::validate_project_target(result, buildings)
        })
    }

    pub(super) fn resolve_completed_projects(
        &mut self,
        route_costs: &mut RouteCostQuery<'_>,
    ) -> Vec<ProjectOutcome> {
        self.project_manager
            .extract_completed()
            .into_iter()
            .map(|project| ProjectOutcome {
                project_id: project.id(),
                result: self.finalize_project(project.into_result(), route_costs),
            })
            .collect()
    }

    pub(super) fn finalize_project(
        &mut self,
        result: ProjectResult,
        route_costs: &mut RouteCostQuery<'_>,
    ) -> Result<ProjectCompletion, ProjectError> {
        match result {
            ProjectResult::ConstructBuilding {
                position,
                definition,
            } => {
                let definition = ValidatedBuildingDefinition::new(definition)
                    .map_err(ProjectError::InvalidDefinition)?;
                let id = self.building_manager.next_available_id();
                let new_building = Building::from_validated(id, position, definition);
                self.add_building_with_route_costs(new_building, route_costs)
                    .map_err(ProjectError::DuplicateBuilding)?;
                Ok(ProjectCompletion::BuildingConstructed(id))
            }
            ProjectResult::UpgradeBuilding {
                target_instance_id,
                new_definition,
            } => {
                let definition = ValidatedBuildingDefinition::new(new_definition)
                    .map_err(ProjectError::InvalidDefinition)?;
                self.building_manager
                    .upgrade_building(target_instance_id, definition)
                    .map_err(ProjectError::MissingBuilding)?;
                Ok(ProjectCompletion::BuildingUpgraded(target_instance_id))
            }
            ProjectResult::RecruitUnit { .. } => Err(ProjectError::UnsupportedRecruitment),
        }
    }
}
