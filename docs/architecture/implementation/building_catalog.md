# Economic building catalog

The game loads [`buildings.toml`](../../../buildings.toml) after the resource
catalog. IDs in construction costs and recipes resolve through that catalog.
Each resulting blueprint is immutable and shared by building instances.

- Each building supplies its own `build_turns`, `max_workers` and `behaviors` list.
  `tier` is numeric metadata. It does not determine production or staffing.
- `BuildingBehavior::Production` owns the available recipes. Each recipe has a
  stable ID and lists total inputs and outputs for one fully staffed turn.
- `BuildingBehavior::StatModifier` describes a typed settlement stat change with
  a base amount and a per-worker amount. A definition can include both behavior
  kinds, without a separate production or modifier field.
- `site_requirements` declare conditions on live map facts. When
  `biome_efficiencies` is present, omitted biomes forbid placement. An absent
  table allows all land biomes at 100% biome efficiency.
- A waterfront requires coastal land. Each mine is a regular blueprint with a
  province deposit requirement for the ore it produces. Its building site can
  differ from the deposit tile.

For example, a sawmill's production behavior is configured as:

```toml
behaviors = [
    { type = "production", recipes = [
        { id = "default", inputs = { wood = 150 }, outputs = { planks = 100 } },
    ] },
]
```

Stat modifier behaviors use `type = "stat_modifier"`, `stat` (a snake-case stat
identifier), `base_amount` and `per_worker_amount`.
Construction costs, recipe quantities, inventory capacity, caravan cargo and
open-offer units are configured in display units. The loader converts one
display unit to 100 integer material units.

A building with one named recipe selects it automatically. A building with
several recipes waits for an agent action:

```json
{"type":"set_building_recipe","building_id":12,"recipe_id":"mixed"}
```

The selected recipe persists across turns. Unselected alternative-recipe
buildings do not submit production demand. A shortage reduces the production
of the selected recipe. The simulation never switches recipes automatically.
An upgrade initializes the new blueprint's recipe selection.

The allocation engine arbitrates competing material and staffing demands.
Production scales the selected recipe by the actual staff and input bottleneck,
rounds consumed inputs up and outputs down, and returns unused grants.
A* accessibility, site efficiency and registered modifiers affect output
through the common production calculator.

The settlement observation exposes each blueprint's available recipe IDs and
full-turn quantities, plus each building's current selection.

## Passive and hybrid buildings

Passive blueprints use the same `[[buildings]]` entries as production blueprints.
For example, the warehouse has `max_workers = 0` and:

```toml
behaviors = [
    { type = "stat_modifier", stat = "inventory_capacity", base_amount = 2000, per_worker_amount = 0 },
]
```

A completed building contributes each modifier's base amount plus its amount
per allocated worker. Distinct modifiers stack additively across behaviors and
buildings. A blueprint may combine production and stat modifiers. Workforce-based
capacity is refreshed at turn end, after the existing stock is settled.

Warehouse capacity, market slots and cargo/offer limits, monument happiness and
wall defense (basis points) are all configured as stat modifiers. Demolition
removes the contributions immediately without destroying stored materials or
caravans already in transit. The [game configuration](../../../configuration.toml)
defines baseline trade limits; each market adds its configured bonuses.

The optional `rules` table contains only construction constraints, not effects:
placement groups and upgrade prerequisites. The monument cap covers completed
and pending buildings. Wall upgrades replace the preceding blueprint, keeping
one wall group slot and supplying only the new level's defense bonus. The
settlement observation exposes configured stat modifiers, actual aggregate
passive effects, current trade limits and applicable placement rules. The
[settlement happiness rules](settlement_happiness.md) use the monument bonus.
The province defense query provides the wall bonus for battle resolution.
