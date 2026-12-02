//! Construction and upgrade requests with explicit costs and typed IDs.
use super::super::Settlement;
use super::super::projects::{Project, ProjectError, ProjectResult};
use crate::buildings::definition::BuildingDefinition;
use crate::economy::ProjectCost;
use crate::ids::{BuildingId, ProjectId};
use crate::world::coordinates::Position;
use std::sync::Arc;

impl Settlement {
    /// Queue construction using the supplied project cost.
    pub fn queue_construction(
        &mut self,
        project_id: ProjectId,
        position: Position,
        definition: Arc<BuildingDefinition>,
        cost: ProjectCost,
    ) -> Result<(), ProjectError> {
        self.queue_project(
            project_id,
            ProjectResult::ConstructBuilding {
                position,
                definition,
            },
            cost,
        )
    }

    // Request upgrading existing building
    pub fn queue_upgrade(
        &mut self,
        project_id: ProjectId,
        target_instance_id: BuildingId,
        new_definition: Arc<BuildingDefinition>,
        cost: ProjectCost,
    ) -> Result<(), ProjectError> {
        self.queue_project(
            project_id,
            ProjectResult::UpgradeBuilding {
                target_instance_id,
                new_definition,
            },
            cost,
        )
    }

    fn queue_project(
        &mut self,
        project_id: ProjectId,
        result: ProjectResult,
        cost: ProjectCost,
    ) -> Result<(), ProjectError> {
        Self::validate_project_definition(&result)?;
        Self::validate_project_target(&result, &self.building_manager)?;
        self.project_manager
            .add_project(Project::new(project_id, result, cost))
            .map_err(ProjectError::DuplicateProject)
    }
}
