# Military

Armies of nations (gameplay specification §10 and §11). An army occupies a
whole province: its position is a province ID, and it moves from province to
province, never tile by tile.

Status: the unit catalogue loaded from `units.toml`, the province graph,
armies, recruitment, upkeep, morale, desertion, grouping, disbanding, marches,
sieges, battles, retreats, conquest and troop visibility are implemented.

| Part | Source |
| --- | --- |
| `UnitCatalog`, `UnitDefinition`, `MilitaryRules`, `UnitTypeId` | [military/unit_catalog.rs](../../../core/src/military/unit_catalog.rs) |
| `ProvinceGraph` | [world/province_graph.rs](../../../core/src/world/province_graph.rs) |
| Content | [units.toml](../../../units.toml) |
| `Unit`, `Army`, `Recruitment`, `ArmyRegistry` | [military/army.rs](../../../core/src/military/army.rs) |
| `MilitaryTurnReport`, `ArmyUpkeepReport` | [military/report.rs](../../../core/src/military/report.rs) |
| Recruitment, grouping, upkeep in World; `Conscription` | [world/state/military.rs](../../../core/src/world/state/military.rs) |
| Battle arithmetic (strength, advantage, walls, losses) | [military/battle.rs](../../../core/src/military/battle.rs) |
| Access, marches, battles, conquest, sieges, garrisons in World | [world/state/war.rs](../../../core/src/world/state/war.rs) |
| `TroopSighting`, `TroopSource`, `Information::TroopPresence` | [intelligence/troops.rs](../../../core/src/intelligence/troops.rs) |
| Troop observations of a turn in World | [world/state/intelligence.rs](../../../core/src/world/state/intelligence.rs) |
| `TroopObservation` and the reader's filter | [application/queries/troop_observation.rs](../../../core/src/application/queries/troop_observation.rs) |
| Tests | [unit_catalog_tests.rs](../../../core/tests/unit_catalog_tests.rs), [army_tests.rs](../../../core/tests/army_tests.rs), [war_tests.rs](../../../core/tests/war_tests.rs), [troop_observation_tests.rs](../../../core/tests/troop_observation_tests.rs) |

## Unit catalogue

`units.toml` holds the common `[rules]` and one `[[units]]` entry per unit
type. `UnitCatalog::standard()` is the bundled file;
`UnitCatalog::load(path, resources)` reads one from disk and
`World::set_unit_catalog` installs it (the game does this at startup). Equipment
names resolve against the resource catalogue, aliases included;
`set_unit_catalog` refuses a catalogue whose equipment the world's resources
lack (`UnitEquipmentUnknown`).

| Unit (`id`) | Equipment | Attack | Defence | Movement | Advantage against | Gold upkeep |
| --- | --- | --- | --- | --- | --- | --- |
| Levy (`levy`) | none | 1 | 1 | 1 | none | 1 |
| Spearmen (`spearmen`) | 25 bronze, 25 planks | 2 | 3 | 1 | cavalry | 1 |
| Archers (`archers`) | 50 planks, 10 tools | 3 | 1 | 1 | spearmen | 1 |
| Cavalry (`cavalry`) | 25 cattle, 25 steel | 3 | 2 | 2 | archers | 2 |
| Siege engines (`siege_engines`) | 50 planks, 25 tools | 1 | 0 | 1 | walls: −25 points of the wall bonus each | 2 |

Upkeep is per soldier per turn; every unit eats 1 food per soldier.

| Rule | Value |
| --- | --- |
| Soldiers per unit | 50 |
| Conscription pool | 10% of a settlement's population (decrees may multiply it) |
| Recruitment | 2 turns |
| Advantage | ×1.5 |
| Morale | 0 to 100, starts at 100; +20 per turn with full upkeep (+30 with tier-2 food), −20 with partial upkeep |
| Battle | the loser loses 30% of its units (rounded up) and 30 morale; strength ±10% |
| Garrison | `levy` units from 5% of the population |

Loading rejects unknown fields, invalid or duplicate IDs, empty names, zero
movement, unknown or zero equipment, advantages against unknown types or the
type itself, a wall bonus reduction outside 0–1, an unknown garrison unit and
contradictory rules.

Walls are a building of the economy; the battle reads their level. The
terrain of a battle comes from `[[terrain]]` in `units.toml`, and
`[rules] siege_production_multiplier` gives the output of a besieged
settlement.

## Armies, recruitment and upkeep (§10)

A **unit** (`Unit`) is `soldiers_per_unit` people of one type with its living
`soldiers`, its `morale` and the settlement it was `raised_in`. An **army**
(`Army`) is a group of one nation's units in one province; its movement is
the speed of its slowest unit (`World::army_movement`). `ArmyRegistry` in World
keeps every army and the recruitments in progress (`Recruitment`).

| Order (`NationAction`) | Effect | Errors |
| --- | --- | --- |
| `recruit_units { settlement_id, unit, units }` | `units_recruited` with `soldiers`, `ready_in_turns` and the `army_id` when ready at once | `unknown_unit_type`, `empty_recruitment`, `unknown_settlement`, `settlement_not_owned`, `conscription_pool_exceeded` (`requested`, `available`), `insufficient_stock` (equipment), `army_ids_exhausted` |
| `disband_army { army_id }` | `army_disbanded` with the `settlement_id` and `soldiers` | `unknown_army`, `army_not_owned`, `not_own_province` |
| `merge_armies { army_id, into }` | `armies_merged` | `same_army`, `unknown_army`, `army_not_owned`, `armies_apart` |
| `split_army { army_id, units }` | `army_split` with the `new_army_id` | `unknown_army`, `army_not_owned`, `invalid_unit_selection` (empty, repeated, outside the army or all of it) |

- **Recruitment (§10.2).** The people leave the settlement's population and
  the equipment the national stock when the order runs, authoritatively: fewer
  people work from the next turn. The units join the nation's army in the
  settlement's province (or a new one) at the end of the turn in which
  `recruitment_turns` run out: ordered in turn T with 2 turns, they act from
  turn T+2. With Mobilization (`instant_recruitment`) they join at once. When
  the settlement changes owner meanwhile, its recruitments are cancelled:
  neither side gets the units, the people return to its population and the
  equipment to its warehouse (`recruits_returned`, `equipment_returned` in
  `OwnershipChange`).
- **Conscription pool.** At most `conscription_share` (10%, ×2 with
  Mobilization) of a settlement's people serve at once, counted from its
  population plus the soldiers raised there who serve or are being recruited
  (`World::conscription`: `serving`, `limit`, `available`).
- **Upkeep (§10.3).** Right after the decree upkeep every nation feeds and
  pays all its armies from the national stock and treasury: `food_upkeep`
  food and `gold_upkeep` gold per soldier (×1.25 with Discipline, rounded up).
  Tier-2 (processed) food is taken first, then tier 1. What is available is
  shared equally, so all units of a nation get the same share and the same
  morale change: +20 with full upkeep, +30 when all the food was tier 2.
  Otherwise the loss follows the shortage: `supplied` is the worse of the food
  and gold shares paid, and the loss is `(1 − supplied) × 20` (×0.5 with
  Discipline), rounded up, so 80% supplied loses 4 and any shortage at least 1.
  Morale stays between 0 and 100. A unit at morale 0
  deserts and is gone; an army without units disappears.
- **Disbanding.** Only in an own province: the living soldiers join the
  settlement of the province where the army stands, not the one they came
  from.
- **Extinction.** A nation that leaves the game takes its armies and
  recruitments with it.

The nation observation shows `military`: own armies with their units, the
recruitments in progress, the conscription pool of every own settlement and
the food and gold upkeep per turn. The nation report shows `military`: the
upkeep paid, the morale change, deserted units and recruits that joined.

## Links to the economy

| What | Where | Effect |
| --- | --- | --- |
| Recruited people leave the settlement, disbanded soldiers join one | `Settlement::remove_population`, `add_population` | fewer workers from the next turn; workers above the population are the settlement's problem |
| Armies eat from the national stock, not from the settlement | `World::pay_army_upkeep` | soldiers are not part of any settlement's needs |
| A settlement under attack produces less (§11.2) | `World::output_factors` | every output × `siege_production_multiplier` (0.5), on top of decree production changes; no tax, no trade |
| Walls (§11.4) | `World::wall_bonus` | `province_fortification_defense_basis_points / 10000` (0.25 / 0.5 / 1.0) plus the owner's decree points / 100 |
| Walls lose a level on conquest (§11.5) | `World::downgrade_fortifications` | each fortification becomes its `upgrade.from` blueprint (`wall_3` → `wall_2` → `wall_1`); `wall_1` is demolished; its upgrades in progress are cancelled; `walls_downgraded` in the battle report |
| Fallen garrison soldiers leave the population | `Settlement::remove_population` | fewer people and workers |
| Military Levy | `World::collect_taxes` | unit equipment (bronze, planks, tools, cattle, steel) is taxed at `min(1, rate × 2)`; `levy_rate` in the tax report |
| War weariness (§8.5) | `World::update_war_weariness` | changed at the end of every turn from wars, lost battles, lost settlements and fallen soldiers (see [nations](nations.md)) |

## War on the map (§11)

Every turn, after the armies are fed (`World::resolve_war`):

1. **Withdrawals.** An army standing where it may no longer be (after a peace
   or a broken alliance) returns to the nearest own province (`withdrawals`
   in the report); without one it is lost.
2. **Marches (§11.1).** `move_army { army_id, province_id }` sets a
   destination; the army enters one province per movement point (the speed of
   its slowest unit) along the shortest route through provinces it may enter:
   its own, its allies', those of nations at war with it, and provinces without
   a settlement. The route is recomputed at every step, so a new peace or war
   changes it. The army stops on arrival, when no route is left (`no_route`)
   and when it enters an enemy province: that is an attack on its settlement
   (`attacking`). Armies of warring nations in a third nation's province pass
   each other.
3. **Battles (§11.3).** One battle in every province (ascending ID) where an
   army of a nation at war with the settlement's owner stands. The attackers
   are all such armies; the defenders are the garrison and the armies of the
   owner and its allies there. Strength of a side:
   `Σ stat × soldiers / 50 × advantage × terrain(unit) × morale / 100`, for
   the defenders also `× terrain defense × walls`, then `× variance` (±10%,
   `set_battle_seed`).
   - Advantage: ×1.5 weighted by the share of enemy soldiers of the types the
     unit beats (spearmen > cavalry > archers > spearmen).
   - Terrain: the most common land biome of the province
     (`World::province_biome`, ties to the earlier biome of `LAND_BIOMES`) and
     its `[[terrain]]` entry in `units.toml` (`World::terrain_modifiers`).
     `unit_modifiers` multiply a unit type on both sides,
     `defender_unit_modifiers` in addition when it defends, `defense` the
     whole defending side. A biome without an entry changes nothing.
   - Walls (§11.4): `1 + wall bonus − 0.25 per attacking siege engine unit`,
     at least 1; the bonus comes from the walls of the province (0.25, 0.5 or
     1.0 for `wall_1`–`wall_3`) and the owner's National Fortification (+10
     points).
   - The higher strength wins; a tie goes to the defenders. Every unit of the
     loser loses 30% of its soldiers (rounded up) and 30 morale (×0.5 with
     Discipline); every unit of the winner loses `30% × loser / winner`
     (rounded down). Units without soldiers are gone; attacking units at
     morale 0 desert.
   - Beaten attackers retreat to the province they came from if they may
     stand there; otherwise they are destroyed. The attack ends.
   - Beaten defenders stay: the battle goes on next turn.
4. **Conquest (§11.5).** The settlement falls when its defenders have no
   soldiers or no morale left, or when there are no defenders at all (then
   without a battle). It passes, with its province, to the attacking nation
   with the most soldiers there; the defending armies there are destroyed.
   `transfer_settlement` applies the conquest penalty, the half tax, the
   capital loss and the extinction of a nation left without settlements. The
   settlement's walls lose one level (`walls_downgraded`).
5. **Sieges (§11.2).** A settlement is under attack while an army of a nation
   at war with its owner stands in its province: it pays no tax, does not
   trade (`settlement_under_attack` for caravan orders, `trade_allowed` false,
   caravans to or from it do not trade) and produces half.

**Terrain table** (`units.toml`, bundled values):

| Biome | Defence | Unit modifiers |
| --- | --- | --- |
| Grassland | 1.0 | cavalry ×1.2 |
| Desert | 1.0 | cavalry ×1.1, archers ×1.1 |
| Forest, Rainforest | 1.15 | cavalry ×0.75, archers ×0.85 |
| Taiga | 1.15 | cavalry ×0.8 |
| Hills | 1.2 | cavalry ×0.85; defending archers ×1.1 |
| Tundra | 1.1 | cavalry ×0.9 |
| Snow | 1.3 | cavalry ×0.6, siege engines ×0.7 |

**Garrison (§11.4).** Levy from 5% of the settlement's people, without upkeep
and outside the conscription pool (`World::garrison`). The fallen leave the
population. It refills to 5% at the end of every turn in which the
settlement is not under attack; a conquered settlement starts empty.

| Order | Effect | Errors |
| --- | --- | --- |
| `move_army { army_id, province_id }` | `army_march_ordered` with the `route` as of now (empty: the army stays) | `unknown_army`, `army_not_owned`, `unknown_province`, `no_route` |

The nation report's `military` adds `withdrawals`, `marches` and `battles`
(every battle the nation took part in, as attacker, defender or ally:
`terrain` and `terrain_defense`, strengths, wall multiplier, winner, losses
in total and `losses_by_nation`, retreated and destroyed armies,
`conquered_by`, `walls_downgraded`). The nation observation shows each army's `destination` and
each own settlement's `garrison`.



## Troop visibility (MGS-45)

Troop presence is the information that is not public (ADR 0006): a nation sees
foreign armies only where it has eyes, and the news may be old. At the end of
every turn, at the final positions of the armies (`World::observe_troops`):

| Observer | Sees | Learns it | When |
| --- | --- | --- | --- |
| Army | its province and the neighbouring ones | its nation and the nation's allies | at once |
| Settlement | its province and the neighbouring ones | the settlement, its nation and the nation's allies | at once |
| Caravan | the provinces of the tiles it passed this turn | its sending settlement | on return, with the market snapshot |

An observation (`Information::TroopPresence` in an `InformationSnapshot`)
records the province, the turn, the observer (`TroopSource`) and every
nation's living soldiers there (`TroopSighting`), not the unit composition.
Nations and settlements keep the latest observation of each province; a newer
one replaces it. Reading them (`troops` in the nation and settlement
observations), a nation's own and its allies' armies are left out by the
relations of now. A province with an empty `troops` list is an observed
absence; a province missing from the list was never observed.


`World::province_graph()` says which provinces border each other: two
provinces are neighbours when a land tile of one shares an edge with a land tile
of the other (ocean tiles and corners connect nothing). The world rebuilds the
graph whenever `set_tile_province` or `set_tile_terrain` changes a tile.

`ProvinceGraph::route(from, to, allowed)` is a breadth-first search in
ascending province ID: the shortest route in provinces through provinces for
which `allowed` holds, so equal routes are always resolved the same way.
Movement will use it with the provinces an army may enter this turn (own,
allied, or of a nation at war with its owner), recomputed every turn from the
current relations, so a route can never cross a neutral province.
