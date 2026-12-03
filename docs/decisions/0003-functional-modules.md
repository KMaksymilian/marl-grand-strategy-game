# 0003 - Functional Modules and Spatial Dependencies

Status: implemented.

## Context

The `domain/services` split scattered related code across technical directories.
Caravan construction also depended on the whole world and confused participant
identities with province indices. This decision follows the method grouping in 0002.

## Decisions

1. **Group by function.** Declare economy, settlements, trade and other
   domain modules at the crate root. Keep terrain, generation and pathfinding
   under `world`. Application commands, queries and turn coordination stay under
   `application`.
2. **Use an unambiguous package name.** Name the Rust package `simulation_core`
   while retaining the `core/` directory, avoiding confusion with Rust's standard library.
3. **Keep coordinate contracts explicit.** Store `Point` and `Position` together,
   preserving unsigned grid indices and signed placement coordinates.
4. **Prepare routes at dispatch.** World queries a route between explicit points.
   Dispatch constructs a caravan from the checked route and funded cargo, then
   adds it to the trade module's `CaravanFleet`. An unreachable endpoint returns
   the cargo through the normal return flow.
5. **Make migration explicit.** Import each functional module directly from
   `simulation_core`. See the migration table in the structure guide.
6. **Keep shared values with their rules.** Economy defines `ProjectCost` and
   buildings defines `StatType`. Settlement consumes both in its project
   lifecycle. Building definitions can describe costs and effects independently
   of settlement state.
7. **Expose map reads and route queries.** The graphical adapter obtains map
   dimensions, terrain and province IDs through shared queries on `Map`. It
   calls `World::path_between` and `World::reachable_from` for overlays.
   Building productivity receives directed route costs from the map-backed
   implementation of `TravelCostSource`.

## Details

- [Code organization](0002-code-organization.md)
- [Project structure and import migration](../architecture/implementation/project_structure.md)
- [Source file and method map](../architecture/implementation/code_map.md)
- [Trading and caravans](../architecture/systems/trading.md)
