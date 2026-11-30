# Economic building catalog

The game loads [`buildings.toml`](../../../buildings.toml) after the resource
catalog. IDs in construction costs and recipes resolve through that catalog.
Each resulting blueprint is immutable and shared by building instances.

- Each building supplies its own `build_turns`, `max_workers` and recipe list.
  `tier` is numeric metadata. It does not determine production or staffing.
- Each recipe has a stable ID and lists total inputs and outputs for one fully
  staffed turn.
- `site_requirements` declare conditions on live map facts. When
  `biome_efficiencies` is present, omitted biomes forbid placement. An absent
  table allows all land biomes at 100% biome efficiency.
- A waterfront requires coastal land. Each mine is a regular blueprint with a
  province deposit requirement for the ore it produces. Its building site can
  differ from the deposit tile.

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
