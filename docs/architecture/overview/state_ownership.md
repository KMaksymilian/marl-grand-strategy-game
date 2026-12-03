# State Ownership and Aggregate Boundaries

`Simulation` runs the global turn. Its `World` resolves typed IDs and
coordinates operations across registered settlements, nations, armies, and the map.
Each aggregate applies changes to its own state.

## Aggregate and ownership view

This diagram documents implemented ownership and consistency responsibilities.

```mermaid
classDiagram
    class Simulation {
        <<coordinator>>
        -pending_decisions
        +step()
    }
    class World {
        <<domainCoordinator>>
        -u64 completed_turn
        -province_settlements
        +add_settlement()
        +queue_construction()
    }
    class SettlementRegistry {
        -BTreeMap settlements
        -next_id
        +get()
        +iter()
    }
    class Settlement {
        <<aggregateRoot>>
        -SettlementId id
        +queue_construction()
        +cancel_project()
    }
    class Nation {
        <<aggregateRoot>>
        -NationId id
    }
    class Army {
        <<aggregateRoot>>
        -ArmyId id
    }
    Simulation "1" *-- "1" World
    Simulation "1" *-- "1" PathFinder : reusable scratch state
    World "1" *-- "1" SettlementRegistry
    World "1" *-- "1" NationRegistry
    World "1" *-- "1" ArmyRegistry
    World "1" *-- "1" Diplomacy
    World "1" *-- "1" Map
    World "1" *-- "1" TerritoryManager
    World "1" *-- "0..*" Province
    World "1" *-- "1" CaravanFleet
    CaravanFleet "1" *-- "0..*" Caravan
    SettlementRegistry "1" *-- "0..*" Settlement
    NationRegistry "1" *-- "0..*" Nation
    ArmyRegistry "1" *-- "0..*" Army
    Nation *-- DecreeBook
    Nation *-- GoldInventory : treasury
    Army *-- Unit
    Settlement *-- SettlementInventoryManager
    Settlement *-- BuildingManager
    Settlement *-- PopulationManager
    Settlement *-- ProjectManager
    Settlement *-- GoldInventory
    Settlement *-- TradeManager
    Settlement *-- TradeBook
    SettlementInventoryManager *-- ResourceInventory : main and production buffer
    ResourceInventory *-- StorageOrder
    BuildingManager *-- Building
    ProjectManager *-- Project
    PopulationManager o-- NeedRegistry : shared Arc
    Building o-- BuildingDefinition : shared Arc
    Project o-- BuildingDefinition : shared Arc
    TerritoryManager *-- Tile
    Tile ..> Project : qualified ID reference
    Tile ..> Building : qualified ID reference
    Settlement ..> ConstructionSpace : lifecycle contract
    BuildingManager ..> TravelCostSource : cost contract
    MapSettlementEnvironment ..|> ConstructionSpace
    MapSettlementEnvironment ..|> TravelCostSource
    World ..> MapSettlementEnvironment : temporary adapter
    MapSettlementEnvironment ..> TerritoryManager : borrowed
    MapSettlementEnvironment ..> Map : borrowed
```

The [target model](../../planning/aggregates.md) describes the long-term
division of responsibilities. The implementation uses one world-level
`Diplomacy` registry for relations between nations.

## Consistency boundaries

| Boundary | Invariant and mutation path |
| --- | --- |
| World layers | Checked tile edits preserve layer shape and update province tile lists. Queries read active caravans through a shared slice. |
| Registration | `World` validates settlement uniqueness, province existence/availability and an empty structural state before updating registry and province index. |
| Local economy | `Settlement` changes private inventories, managers and projects through commands and shared turn phases. |
| Commands | The settlement dispatcher maps command values and domain errors. It calls `World` by `SettlementId`, and `Settlement` validates workers, recipes, storage order and market offers. |
| Spatial construction | `World` checks province membership; `Settlement` requests reservation/finalization through `ConstructionSpace`; the world adapter validates land and global occupancy. |
| Cancellation | `Settlement` checks the exact project/settlement reservation before removal; an upgrade retains its building. |
| Global turn | `Simulation` preflights all existing project memberships before consuming decisions. It schedules each phase by ID. `World` supplies the spatial adapter and happiness inputs when finishing the settlement turn. |
| Trading | `World::order_caravan` checks the destination, diplomacy, siege status and active caravan usage. `Settlement` validates local limits, reserves funds and matches books. `World` routes departures and queues returns. |
| Nation policy | `World` supplies decree rules, owned settlement counts and slots derived from happiness. `Nation` validates decree transitions and handles treasury payments or cooldown. |
| Armies | `World` resolves owners and provinces. `Army` applies battle losses. `ArmyRegistry` coordinates splits, merges, and morale and desertion updates. The unit roster stays private. |

These are synchronous in-memory operations using exclusive Rust borrows. There is no global rollback for panics, process failures or already completed turns.

## Identity and access

`SettlementId` is unique within the world's registry. `BuildingId` and `ProjectId`
are local to one settlement. Occupancy uses `(SettlementId, local ID)` references;
province IDs remain independent `usize` values. A definition string ID identifies
a blueprint, not a runtime building.

The registry and settlement views expose shared references. `TileView` borrows
terrain and actual project/building objects; it does not duplicate ownership.

Building position is an immutable value on the instance. The global occupancy
registry stores the reverse position-to-identity lookup; it does not own a second
building. Registration and completion coordinate both views. See
[position responsibility](../systems/buildings.md#position-and-spatial-independence).

`SettlementRegistry` resides in `world/settlement_registry.rs` and is owned by
`World`. Individual settlements do not depend on the registry; see its
[module responsibility](../systems/settlement_registry.md).


Details: [registry](../systems/settlement_registry.md),
[settlements](../systems/settlements.md), [territory](../systems/territory.md).
