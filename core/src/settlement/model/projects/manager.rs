use crate::economy::allocation::{AllocationRecipient, AllocationResult, DemandRequest};
use crate::ids::{BuildingId, ProjectId};
use crate::settlement::projects::{Project, ProjectError, ProjectOutcome, ProjectResult};

#[derive(Debug, Clone)]
pub struct ProjectManager {
    active_projects: Vec<Project>,
    /// Lowest ID never used by this settlement; IDs are not reused after completion.
    next_id: u64,
}

impl ProjectManager {
    pub fn new() -> Self {
        Self {
            active_projects: Vec::new(),
            next_id: 1,
        }
    }

    /// Next unused project ID, or `None` once every `u32` ID has been used.
    pub fn next_id(&self) -> Option<ProjectId> {
        u32::try_from(self.next_id).ok().map(ProjectId)
    }

    pub(in crate::settlement) fn active_projects(&self) -> &[Project] {
        &self.active_projects
    }

    pub(in crate::settlement) fn cancel(
        &mut self,
        id: ProjectId,
        release: impl FnOnce(&Project) -> Result<(), ProjectError>,
    ) -> Result<(), ProjectError> {
        let index = self
            .active_projects
            .iter()
            .position(|project| project.id() == id)
            .ok_or(ProjectError::MissingProject(id))?;
        release(&self.active_projects[index])?;
        self.active_projects.remove(index);
        Ok(())
    }

    pub(in crate::settlement) fn discard_upgrades_for(&mut self, id: BuildingId) {
        self.active_projects.retain(|project| {
            !matches!(project.result(), ProjectResult::UpgradeBuilding { target_instance_id, .. } if *target_instance_id == id)
        });
    }

    /// Removes invalid projects in queue order before they can request materials.
    pub(in crate::settlement) fn reject_invalid(
        &mut self,
        mut validate: impl FnMut(&Project) -> Result<(), ProjectError>,
    ) -> Vec<ProjectOutcome> {
        let mut outcomes = Vec::new();
        self.active_projects.retain(|project| {
            if let Err(error) = validate(project) {
                outcomes.push(ProjectOutcome {
                    project_id: project.id(),
                    result: Err(error),
                });
                return false;
            }
            true
        });
        outcomes
    }

    pub fn add_project(&mut self, mut project: Project) -> Result<(), ProjectId> {
        if self
            .active_projects
            .iter()
            .any(|existing| existing.id == project.id)
        {
            return Err(project.id);
        }
        project.remaining_cost.normalize();
        self.next_id = self.next_id.max(u64::from(project.id.0) + 1);
        self.active_projects.push(project);
        Ok(())
    }

    /// 1.Demand Phase
    pub fn generate_requests(&self) -> Vec<DemandRequest> {
        self.active_projects
            .iter()
            .filter_map(|project| {
                let request = project.as_demand_request();
                if request.demand.is_empty() {
                    None
                } else {
                    Some(request)
                }
            })
            .collect()
    }

    /// 2. Progress phase
    pub fn process_allocation(&mut self, allocations: &AllocationResult) {
        for project in &mut self.active_projects {
            let grants = allocations.get(&AllocationRecipient::Project(project.id));
            project.resolve_allocation(grants);
        }
    }

    /// 3. Finalization phase
    pub fn extract_completed(&mut self) -> Vec<Project> {
        let mut completed = Vec::new();
        let mut i = 0;

        while i < self.active_projects.len() {
            if self.active_projects[i].is_completed() {
                completed.push(self.active_projects.remove(i));
            } else {
                i += 1;
            }
        }

        completed
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::economy::allocation::AllocationResult;
    use crate::settlement::projects::{Project, ProjectCost, ProjectResult};
    use crate::test_support::material;
    use std::collections::HashMap;

    #[test]
    fn project_ids_are_never_reused() {
        let mut manager = ProjectManager::new();
        assert_eq!(manager.next_id(), Some(ProjectId(1)));
        let project = |id| {
            Project::new(
                ProjectId(id),
                ProjectResult::RecruitUnit {},
                ProjectCost::default(),
            )
        };
        manager.add_project(project(7)).unwrap();
        assert_eq!(manager.next_id(), Some(ProjectId(8)));
        manager.add_project(project(3)).unwrap();
        assert_eq!(manager.next_id(), Some(ProjectId(8)));
        manager.extract_completed();
        assert!(manager.active_projects.is_empty());
        assert_eq!(manager.next_id(), Some(ProjectId(8)));
        manager.add_project(project(u32::MAX)).unwrap();
        assert_eq!(manager.next_id(), None);
    }

    #[test]
    fn direct_project_registration_normalizes_zero_costs() {
        let mut manager = ProjectManager::new();
        manager
            .add_project(Project {
                id: ProjectId(1),
                result: create_dummy_result(),
                remaining_cost: ProjectCost {
                    needed_resources: HashMap::from([(material("wood"), 0)]),
                    turn_cost: 1,
                },
            })
            .unwrap();
        assert!(manager.generate_requests().is_empty());
        assert_eq!(manager.active_projects[0].remaining_cost.turn_cost, 1);
        manager.process_allocation(&HashMap::new());
        assert_eq!(manager.extract_completed().len(), 1);
    }

    #[test]
    fn duplicate_project_ids_are_rejected() {
        let mut manager = ProjectManager::new();
        manager.add_project(create_test_project(7, 1, 1)).unwrap();
        assert_eq!(
            manager.add_project(create_test_project(7, 2, 2)),
            Err(ProjectId(7))
        );
        assert_eq!(manager.active_projects.len(), 1);
        assert_eq!(
            manager.active_projects[0].remaining_cost.needed_resources[&material("wood")],
            1
        );
    }

    // --- Helpers ---

    fn create_dummy_result() -> ProjectResult {
        ProjectResult::RecruitUnit {}
    }

    fn create_test_project(id: u32, wood_cost: u32, turn_cost: u32) -> Project {
        let mut resources = HashMap::new();
        if wood_cost > 0 {
            resources.insert(material("wood"), wood_cost);
        }

        Project::new(
            ProjectId(id),
            create_dummy_result(),
            ProjectCost {
                needed_resources: resources,
                turn_cost,
            },
        )
    }

    // --- Tests ---

    #[test]
    fn test_add_project_increases_active_count() {
        // Arrange
        let mut manager = ProjectManager::new();
        let project = create_test_project(1, 100, 5);

        // Act
        manager.add_project(project).unwrap();

        // Assert
        assert_eq!(
            manager.active_projects.len(),
            1,
            "Project should be added to the active list"
        );
        assert_eq!(
            manager.active_projects[0].id,
            ProjectId(1),
            "The added project should retain its ID"
        );
    }

    #[test]
    fn test_generate_requests_filters_empty_demands() {
        // Arrange
        let mut manager = ProjectManager::new();

        // Project 1 needs 50 Wood
        manager.add_project(create_test_project(1, 50, 2)).unwrap();
        // Project 2 needs NO resources (0 Wood), only 2 turns to finish
        manager.add_project(create_test_project(2, 0, 2)).unwrap();
        // Project 3 needs 10 Wood
        manager.add_project(create_test_project(3, 10, 1)).unwrap();

        // Act
        let requests = manager.generate_requests();

        // Assert
        assert_eq!(
            requests.len(),
            2,
            "Should only generate requests for projects that actually need resources"
        );

        let request_ids: Vec<u32> = requests
            .iter()
            .map(|req| match req.recipient {
                AllocationRecipient::Project(id) => id.0,
                _ => unreachable!(),
            })
            .collect();
        assert!(
            request_ids.contains(&1),
            "Project 1 should generate a request"
        );
        assert!(
            !request_ids.contains(&2),
            "Project 2 should NOT generate a request"
        );
        assert!(
            request_ids.contains(&3),
            "Project 3 should generate a request"
        );
    }

    #[test]
    fn test_process_allocation_routes_grants_to_correct_projects() {
        // Arrange
        let mut manager = ProjectManager::new();

        // P1 needs 100 Wood, P2 needs 50 Wood
        manager.add_project(create_test_project(1, 100, 2)).unwrap();
        manager.add_project(create_test_project(2, 50, 2)).unwrap();

        let mut allocations: AllocationResult = HashMap::new();

        // Grant 40 Wood to Project 1
        let mut p1_grants = HashMap::new();
        p1_grants.insert(material("wood"), 40);
        allocations.insert(AllocationRecipient::Project(ProjectId(1)), p1_grants);

        // Act
        manager.process_allocation(&allocations);

        // Assert
        // Project 1 should have its wood need reduced from 100 to 60, and turns reduced to 1
        assert_eq!(
            *manager.active_projects[0]
                .remaining_cost
                .needed_resources
                .get(&material("wood"))
                .unwrap(),
            60
        );
        assert_eq!(manager.active_projects[0].remaining_cost.turn_cost, 1);

        // Project 2 received no grants, but its turn counter should still drop by 1
        assert_eq!(
            *manager.active_projects[1]
                .remaining_cost
                .needed_resources
                .get(&material("wood"))
                .unwrap(),
            50
        );
        assert_eq!(manager.active_projects[1].remaining_cost.turn_cost, 1);
    }

    #[test]
    fn test_extract_completed_removes_finished_and_keeps_pending() {
        // Arrange
        let mut manager = ProjectManager::new();

        // Setup 3 projects
        manager.add_project(create_test_project(1, 10, 1)).unwrap(); // Needs 10 Wood, 1 Turn
        manager.add_project(create_test_project(2, 50, 5)).unwrap(); // Needs 50 Wood, 5 Turns
        manager.add_project(create_test_project(3, 0, 1)).unwrap(); // Needs 0 Wood, 1 Turn

        // We simulate a turn passing where Project 1 gets what it needs,
        // Project 2 gets nothing, and Project 3 (which only needs a turn) advances.
        let mut allocations: AllocationResult = HashMap::new();
        let mut p1_grants = HashMap::new();
        p1_grants.insert(material("wood"), 10);
        allocations.insert(AllocationRecipient::Project(ProjectId(1)), p1_grants);

        manager.process_allocation(&allocations);

        // Act
        let completed_projects = manager.extract_completed();

        // Assert
        // P1 is done (got 10 wood, turn dropped to 0)
        // P3 is done (needed 0 wood, turn dropped to 0)
        // P2 is NOT done (turn dropped to 4, still needs 50 wood)
        assert_eq!(
            completed_projects.len(),
            2,
            "Should extract exactly two completed projects"
        );
        assert_eq!(
            manager.active_projects.len(),
            1,
            "Should leave exactly one active project behind"
        );

        // Verify correct projects were extracted
        let completed_ids: Vec<u32> = completed_projects.iter().map(|p| p.id.0).collect();
        assert!(
            completed_ids.contains(&1),
            "Completed project 1 should be extracted"
        );
        assert!(
            completed_ids.contains(&3),
            "Completed project 3 should be extracted"
        );

        // Verify correct project remains active
        assert_eq!(
            manager.active_projects[0].id,
            ProjectId(2),
            "Incomplete project 2 should remain active"
        );
    }
}
