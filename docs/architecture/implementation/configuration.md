# Configuration Reference

The game reads its rules from TOML files in the repository root. Each file has
its own loader with a private `Raw*` structure, `serde(deny_unknown_fields)`
and validation into a public model; an unknown or misspelled key is an error,
not a silent default. A scenario (`scenarios/*.toml`) names the map, the
settlements and their opening decisions, and loads every rule file through
`ScenarioConfig::build`.

| File | Loader | Contents |
| --- | --- | --- |
| `configuration.toml` | `Configuration` | economy: national stock, building productivity, trade limits, caravan speed |
| `resources.toml` | `ResourceCatalog` | materials, categories, tiers, deposits |
| `settlement_needs.toml` | `NeedRegistry` | population need tiers |
| `settlement_start.toml` | `SettlementStart` | starting stock and buildings |
| `buildings.toml` | `BuildingCatalog` | blueprints, recipes, costs, rules (walls, monuments) |
| `settlement_happiness.toml` | `HappinessRules` | happiness bands, demographics, gold income |
| `decrees.toml` | `DecreeCatalog` | decrees, upkeep, slots, effects |
| `diplomacy.toml` | `DiplomacyRules` | truce, reputation, tariffs, war weariness |
| `units.toml` | `UnitCatalog` | unit types, military rules, siege production, battle terrain |

## configuration.toml

`Configuration::load(path)` reads a file and calls `from_toml`. The validated
model is `Configuration -> EconomyConfiguration`.

```toml
[economy]
national_stock_capacity_per_settlement = 500
caravan_speed = 10

[economy.building_productivity]
full_productivity_cost = 100
zero_productivity_cost = 300

[economy.trade_limits]
caravan_slots = 2
offer_slots = 4
caravan_cargo = 400
open_offer_units = 800
```

- `building_productivity` is required; full-productivity cost must be strictly
  below zero-productivity cost (A* movement-cost units).
- `national_stock_capacity_per_settlement` (material units) and `trade_limits`
  are optional; without them the world keeps its defaults.
- `caravan_speed` is optional (default 10) and must be positive: the map tiles
  a caravan moves per turn, each way. A nation's decrees change it by their
  `caravan_speed` fraction (Free Trade +25%: 12), rounded down, at least 1.

```mermaid
flowchart TD
    Load[Configuration.load with path] --> Read{Read file succeeds?}
    Read -->|No| ReadError[ConfigurationError.Read]
    Read -->|Yes| Parse[Deserialize private Raw structs]
    Parse --> Valid{Required fields and types valid, no unknown fields?}
    Valid -->|No| ParseError[ConfigurationError.Parse]
    Valid -->|Yes| Policy{full cost less than zero cost?}
    Policy -->|No| CostError[ConfigurationError.InvalidTravelCosts]
    Policy -->|Yes| Speed{caravan_speed absent or positive?}
    Speed -->|No| SpeedError[ConfigurationError.ZeroCaravanSpeed]
    Speed -->|Yes| Model[Return validated Configuration]
```

## Gameplay rules added to the other files

- `units.toml`, `[rules] siege_production_multiplier` (0.0–1.0, default 1.0):
  output of a settlement under attack; 0.5 in the bundled file.
- `units.toml`, `[[terrain]]`: battle modifiers of a land biome (`biome`,
  `defense`, `unit_modifiers`, `defender_unit_modifiers`). A battle uses the
  most common land biome of the province; a biome without an entry changes
  nothing. Multipliers must be finite and not negative, `defense` positive;
  each biome at most once, never `ocean`.
- `diplomacy.toml`, `[tariffs]`: the whole customs duty of a trade per
  relation; each nation takes half, times its decree `tariff_multiplier`.
- `diplomacy.toml`, `[war_weariness]` (all fields required, finite, not
  negative): `per_war_turn`, `aggressor_multiplier`, `per_lost_battle`,
  `per_lost_settlement`, `casualty_points`, `peace_recovery`.

## World-generation parameters

`world/generation/config.rs` defines dimensions, province count/iterations, seeds,
noise, warp and elevation tuning. `WorldBuilder::generate_default` uses their Rust
defaults; `generate` accepts explicit parameter values. Optional missing seeds can
introduce randomness. These structs are not deserialized from TOML; scenarios
give the map seed and size.

Sources: [runtime parser](../../../core/src/configuration.rs),
[scenario loader](../../../core/src/application/scenario.rs),
[unit catalogue](../../../core/src/military/unit_catalog.rs),
[diplomacy rules](../../../core/src/nation/diplomacy.rs),
[world parameters](../../../core/src/world/generation/config.rs).
