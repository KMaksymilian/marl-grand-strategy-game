# Headless scenarios

Run the reference scenario from the repository root.

```sh
cargo run -p simulation_core --example headless -- --scenario scenarios/reference-trade.toml
```

Append `--jsonl` to print the full Rust report for each of the 500 turns. The
reference scenario starts a plantation and a bakery in separate settlements.
The opening decisions publish a grain offer and send a caravan to buy it. The
buyer receives 1,000 inventory units when the caravan returns.

`application::scenario::Scenario::load` builds a fresh simulation at turn zero.
`turn_limit` sets the horizon for the runner. `rules_directory` is resolved
relative to the scenario file and contains the existing resource, economy,
building, needs, happiness, military, decree and diplomacy TOML files.

- An authored map uses rectangular `province_rows`, with elevation and moisture
  in 0–1. Its layout is fixed. A generated map takes `width`, `height` and
  `province_count`, and its generation is driven by the scenario `seed`.
- Each settlement specifies a province, optional starting gold, starting
  population, warehouse capacity, materials and initial buildings. Authored
  maps require capital coordinates. On generated maps, omitted coordinates
  select the first legal capital site in the specified province. A seed
  whose province has no legal site fails during scenario startup.
  The engine assigns settlement IDs in file order starting at zero. Building
  IDs are local to each settlement. Startup rejects invalid stock, placement,
  building definitions and staffing before any turns run.
- Stock and capacity fields use display units. Action quantities use inventory
  units. One display unit corresponds to 100 inventory units. Gold has its own
  unit.
- The standalone runner queues `opening_decisions` on turn zero. Policy runners
  can choose their own first batch through the
  [turn contract](turn_contract.md).
