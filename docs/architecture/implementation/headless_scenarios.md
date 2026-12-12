# Headless scenarios

Run the reference scenario from the repository root.

```sh
cargo run -p simulation_core --example headless -- --scenario scenarios/reference-trade.toml
```

Append `--jsonl` to print the full Rust report for each of the 500 turns. The
reference scenario starts a plantation and a bakery in separate settlements.
The opening decisions publish a grain offer and send a caravan to buy it. The
buyer receives 10 grain when the caravan returns.

The [continental training scenario](../../../scenarios/continental-training.toml)
provides five coastal nations, each with four adjoining provinces of 40–50
land tiles and 175–177 land tiles in total.
The map uses the generated Voronoi layout and noise-based elevation and moisture.
All nine biomes occur on the map. Its 880 land tiles form one continent surrounded
by ocean. Ocean tiles are excluded from the province size targets.
Each province starts with one settlement and no buildings. Population, stock,
storage capacity and local gold come from [settlement_start.toml](../../../settlement_start.toml).
National treasuries start empty. The episode lasts 100 turns.

Open the map in the game viewer from the repository root.

```sh
cargo run -p marl_grand_strategy -- --scenario scenarios/continental-training.toml
```

Press `1` for the terrain and biomes or `2` for the political map. Use the
mouse wheel to zoom and `W`, `A`, `S`, `D` to move around the map.

In an [ML Brains run configuration](../../planning/ml-brains/cli.md), set
`scenario = "scenarios/continental-training.toml"` and
`expected_turn_limit = 100`. The same map is used across episode seeds.

`application::scenario::Scenario::load` builds a fresh simulation at turn zero.
`turn_limit` sets the horizon for the runner. `rules_directory` is resolved
relative to the scenario file and contains the existing resource, economy,
building, needs, happiness, military, decree and diplomacy TOML files.

- An authored map uses rectangular `province_rows`, with elevation and moisture
  in 0–1. Its layout is fixed. A generated map takes `width`, `height` and
  `province_count`. By default its generation is driven by the scenario `seed`.
  Set `[map].seed` to hold geography fixed across episode resets.
- A generated map's optional `[map.generation]` table tunes the terrain noise
  scales, domain warp, elevation offset, coast falloff and Voronoi iterations.
  `tile_coast = true` keeps the shoreline determined by elevation tile by tile
  and assigns the water to a separate, uninhabited province.
  Optional `province_centers` supply one unique `{ x, y }` site per province in
  province ID order. With `voronoi_iterations = 1` the builder uses those sites
  directly for the Voronoi assignment.
- Each settlement specifies a province, capital and initial buildings.
  Its `[settlements.start]` table specifies population, warehouse capacity,
  materials and optional starting gold. A settlement without an inline table
  uses the shared `settlement_start` file, when configured. The loader
  resolves that file relative to `rules_directory`. The legacy `gold` field on
  `[[settlements]]` overrides gold from either profile.
  The engine assigns settlement IDs in file order starting at zero. Building
  IDs are local to each settlement. Startup rejects invalid stock, placement,
  building definitions and staffing before any turns run.
- Stock, capacity and action quantities use the same whole material units.
  Trade prices are whole gold per material unit.
- The standalone runner queues `opening_decisions` on turn zero. Policy runners
  can choose their own first batch through the
  [turn contract](turn_contract.md).
