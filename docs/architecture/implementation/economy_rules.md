# Economy Implementation: Quantities and Algorithms

This document describes the implemented local resource economy of one settlement

## 1. Resources and Units

| Type     | Role                                                                       | Uses warehouse capacity |
| -------- | -------------------------------------------------------------------------- | ----------------------- |
| `Labour` | Available workers for the turn                                             | No, in `total_amount()` |

The [resource catalog](resource_catalog.md) defines materials and food classes.
Recipes, population needs and projects specify how much of each material they use.

The engine uses integer inventory units. **100 inventory units equal one
displayed material unit.** Loaders multiply whole displayed quantities by 100
with checked arithmetic. This applies to starting stock and capacity, building
costs and recipes, and military equipment and food upkeep. Settlement need
tiers use the explicit `inventory_units_per_resident_per_turn` field directly.
For example, `wood = 20` in a need tier requests 0.20 displayed wood per
resident each turn.

Gold is a separate whole currency. A trade price is whole gold per inventory
unit, so trading 250 inventory units at a price of 3 transfers 750 gold. People,
workers and gold costs in configuration use their own whole units. Target load
and satisfaction are dimensionless `f32` coefficients. Allocation uses `u128`
intermediates. Production combines repeated amounts with `u64` and computes
its scale as a fraction using `u128`.

## 2. Warehouse and Production Buffer

`ResourceInventory` owns its stock, shared material capacity and `StorageOrder`. Capacity limits the sum of materials. Read it through `capacity()` and change it through `set_capacity()`.

| Method | Behavior |
| --- | --- |
| `new(capacity)` | Creates an empty inventory |
| `with_resource_catalog(capacity, catalog)` | Creates an empty inventory with that catalog's materials and initial storage order |
| `storage_order()`, `set_storage_order(materials)` | Read or atomically replace this inventory's admission order |
| `add_batch(batch)` | Admits a batch in this inventory's order and returns rejected quantities as `InventoryRejection` values |
| `total_amount()` | Sums materials in `u64`, excluding `Labour` |
| `capacity()` | Returns the current material limit |
| `set_capacity(capacity)` | Returns `Result<(), CapacityError>`; rejects a limit below stored materials without changing capacity or stock |
| `add(resource, amount)` | Returns `InventoryAddResult { accepted, rejected }`; material additions are limited by free space and `Labour` only by its `u32` counter |
| `consume(resource, amount)` | Withdraws the whole quantity and returns `true`; returns `false` without a partial withdrawal if stock is insufficient |

`SettlementInventoryManager` owns `main` and `pending_production`, initially with the same capacity and catalog. Unused material grants return to `main`; products enter the buffer. At the end of turn accounting, `commit_pending_production()` drains the buffer into `main` through `add_batch`. The manager attaches turn-report stages to inventory rejections.

### Inventory Storage Priorities

Each `ResourceInventory` owns an independent `StorageOrder`, a persistent list from first admitted to last. Batch admission uses the receiving inventory's order.

`set_storage_order(materials: impl AsRef<[ResourceType]>)` accepts vectors, slices and arrays. Every material in the inventory's catalog must occur exactly once.

The settlement command validates both inventories before applying the chosen order to the warehouse and production buffer. Each inventory then enforces its order during admission. Changing it affects future admissions and preserves existing stock and demand allocation.

Products are visible in the warehouse after the turn ends, but do not participate in that turn's earlier allocation.

`refresh_labor_capacity(population)` directly sets `Labour` to the population count. Labour is renewed every turn.


### Material Balance in the Turn Report

`TurnReport.inventory` contains opening/closing material stock, production, internal returns, trade reservations/receipts, consumption by population/projects/buildings and stage-specific losses.
Trade receipts join production for ordered buffer/warehouse admission. Gold and
cargo in transit are outside the material snapshots; see [trading](../systems/trading.md).
For every material, `report.inventory.is_balanced()` checks:

```text
opening stock + produced + trade received
    = closing stock + population consumed + project consumed
      + production inputs consumed + trade reserved + taxed + losses
```

Opening material and gold snapshots are taken after commands and include
escrow for caravan orders awaiting departure. Cargo already travelling is
accounted for in its own trade book. An unloading caravan contributes receipts
in the turn it is collected. `TurnReport::is_gold_balanced()` checks the
settlement's gold across the same economic phases.

```text
opening gold + credited trade receipts + credited regular income
    = closing gold + market and caravan reservations
```

The liquid gold balance has capacity `u64::MAX`. Regular income reports both
what was earned and what fit. Trade reports distinguish credits from overflow.
A subsidy checks that the request is funded and debits only the amount admitted
by the receiving settlement. A treasury deposit reports the amount it credited.
Army upkeep records paid gold and the materials withdrawn from national stock.
Production tax and the army gold upkeep multiplier normalize rates to six
decimal places before multiplying. The tax floors the product for each
material. Gold upkeep rounds up to the next whole coin when needed.


## 3. Demand Recipients

```rust
pub struct BuildingId(pub u32);
pub struct ProjectId(pub u32);

pub enum AllocationRecipient {
    Population,
    Building(BuildingId),
    Project(ProjectId),
}

pub struct DemandRequest {
    pub recipient: AllocationRecipient,
    pub demand: HashMap<ResourceType, u32>,
}

pub type AllocationResult =
    HashMap<AllocationRecipient, HashMap<ResourceType, u32>>;
```

IDs are local to a settlement.  A missing recipient or resource in the result means a zero grant.



## 4. Proportional Integer Allocation

`AllocationEngine::execute(&mut inventory, requests)` distributes each resource independently. For one resource, let:

- `d_i` be the combined demand of recipient i;
- `D = sum(d_i)` be total demand;
- `A` be available stock;
- `B = min(A, D)` be the allocation budget.

Zero demands are skipped. A resource is not allocated when `B = 0`. Otherwise:

```text
base share i     = (d_i * B) / D    [integer division]
remainder i      = (d_i * B) % D
remaining budget = B - sum(base shares)
```

Remaining units go one at a time to recipients with the largest remainders. Equal remainders are resolved using `AllocationRecipient` order: population, buildings by ascending ID, then projects by ascending ID.

| Available resource | Demands                       | Grants                     |
| ------------------ | ----------------------------- | -------------------------- |
| 100 wood           | Buildings 1 and 2: 150 and 50 | 75 and 25                  |
| 1 wood             | Projects 1 and 2: 1 each      | Project 1: 1; project 2: 0 |
| 100 workers        | Buildings 1 and 2: 40 and 80  | 33 and 67                  |

## 5. Building Production

### Demand

A new `Building` has `is_active = true`, `current_workers = 0` and `target_load = 0.0`. `set_target_load()` sets the requested operating load and rejects non-finite values or values outside 0–1 without changing state. Load must be set before production starts. Calculations use `f64` after converting the stored `f32`.

```text
labour     = floor(max_workers * target_load)
each input = floor(base_input * target_load)
```

Only the selected recipe contributes production input demand. An inactive
building or a production building awaiting recipe selection submits no demand.

### Execution

`BuildingBehavior::Production` contains the available named recipes. Only the
selected recipe executes, using the following scale:

```text
s = min(current_workers / max_workers,
        remaining_input_1 / base_input_1,
        remaining_input_2 / base_input_2, ...)
input consumption = ceil(base_input * s)
output quantity   = floor(base_output * s * location_productivity)
```


Example: a building has 10 of 10 workers. A recipe requires 10 wood and 5 grain, but grants contain 10 wood and 2 grain. Its scale is 2/5. It consumes 4 wood and 2 grain, produces 8 stone from a base output of 20 at full location productivity and returns 6 wood. At 50% location productivity it consumes the same materials and produces 4 stone.


## 6. Population Needs

`NeedTier` stores `min_population` and `needs_per_capita: HashMap<ResourceType, u32>`. `NeedRegistry` selects all tiers whose thresholds are reached. Needs accumulate; a higher tier does not replace a lower one.

```text
required_resource = population * sum(active per-capita needs for this resource)
```

`generate_requests()` produces one combined `Population` request.

`process_allocation()` evaluates grants against that same integer demand and returns `ConsumptionResult`.

```text
satisfaction_percent = sum(min(granted_resource, required_resource))
                       / sum(required_resource)
```

## 7. Sources and Verification

| Area | Code |
| --- | --- |
| Resources and capacity | [inventory.rs](../../../core/src/domain/economy/inventory.rs) |
| Recipients and remainders | [allocation.rs](../../../core/src/domain/economy/allocation.rs) |
| Production | [domain/buildings/building.rs](../../../core/src/domain/buildings/building.rs) |
| Definitions and validation | [definition.rs](../../../core/src/domain/buildings/definition.rs) |
| Shared blueprint registry | [catalog.rs](../../../core/src/domain/buildings/catalog.rs) |
| Population needs | [population.rs](../../../core/src/domain/settlement/model/economy/population.rs) |
| Warehouse and buffer | [inventory_manager.rs](../../../core/src/domain/settlement/model/economy/inventory.rs) |
