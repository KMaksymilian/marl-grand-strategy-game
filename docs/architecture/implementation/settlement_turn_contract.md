# Settlement Turn Contract v1

`simulation_core::application::turn_contract` defines the Rust boundary for a
headless runner. Start with `observe(&simulation, turn_limit)` and send one
`TurnRequestV1` containing the decisions for the next turn. Use the same episode
turn limit for every call.

The runner receives observations keyed by settlement ID. JSON object keys are
strings, such as `"1"`. Pass each policy only its own observation and its own
decision results. The fixed `action_types` list is shared across policies. Each
observation includes local inventory, needs, workforce, building and site data,
plus public partner information and dated market snapshots. See
[settlement observations](settlement_observations.md) for field definitions.

## Requests

`version` is `1`. `turn` is the number of completed turns on which the decisions
are based. It starts at zero in a new simulation. An omitted or empty `decisions`
list leaves every settlement idle for that turn. A settlement can submit one
decision containing an ordered list of actions. Omitted settlements take no new
actions. The engine executes decisions by ascending settlement ID and processes
each decision's actions in list order.

This example submits a valid request for a settlement with no gold. Clearing
the market can succeed, and funding the caravan is decided by Rust.

```json
{
  "version": 1,
  "turn": 0,
  "decisions": [
    {
      "settlement_id": 1,
      "actions": [
        { "type": "clear_market_offers" },
        {
          "type": "order_caravan",
          "receiver_id": 2,
          "offers": [{ "resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3 }]
        }
      ]
    }
  ]
}
```

All settlement action types are available to submit, without a legality mask.
The engine validates parameters against the world at execution time.

| Type | Parameters |
| --- | --- |
| `construct` | `building_type`, `position` with integer `x` and `y` |
| `upgrade` | `building_id`, `building_type` |
| `cancel_project` | `project_id` |
| `set_building_workers` | `building_id`, `workers` |
| `set_storage_order` | `order`, an ordered array of material IDs |
| `publish_market_offers` | `offers` |
| `clear_market_offers` | None |
| `order_caravan` | `receiver_id`, `offers` |
| `demolish` | `building_id` |
| `set_building_recipe` | `building_id`, `recipe_id` |

Settlement, building instance and project IDs are unsigned integers. Building
type, recipe and material IDs are strings, as received in observations. Worker
counts and offer values are unsigned integers. `offers` is an ordered array of
objects with `resource`, `side` (`buy` or `sell`), `units` and `price_per_unit`.
Material quantities use integer inventory units. An offer price is in gold per
inventory unit.

## Results and errors

`step` returns `state` with the next set of observations and `decisions` with
the applied or rejected result of each action. Each result includes its
zero-based `index`, action `kind`, and `outcome`. The example actions can produce
these outcomes when the ordering settlement has zero gold.

```json
{
  "settlement_id": 1,
  "results": [
    {
      "index": 0,
      "kind": "clear_market_offers",
      "outcome": { "status": "applied", "effect": { "effect": "market_offers_cleared" } }
    },
    {
      "index": 1,
      "kind": "order_caravan",
      "outcome": {
        "status": "rejected",
        "error": { "reason": "insufficient_gold", "requested": 3, "available": 0 }
      }
    }
  ]
}
```

A rejected action leaves state unchanged by that action and execution continues.
An invalid batch envelope, such as an unsupported version, mismatched turn,
unknown submitting settlement or duplicate submitting settlement, returns a
`TurnContractError` before advancing the turn. A failed simulation preflight
leaves the batch unapplied. `state.episode_ended` is true on reaching the
configured turn limit. The final state is returned and further steps return an
episode-ended error when called with the current turn.
