# Turn contract

The [Rust turn contract](../../../core/src/application/turn_contract.rs)
exposes one turn interface for nations and settlements. Both roles receive
observations from the same opening state. The runner collects their decisions
before submitting a single batch to Rust.

## Opening state

Call `observe(&simulation, turn_limit)` for the initial `TurnState`. The bridge
returns that state from `reset`. The state includes the number of completed
turns, the episode limit and end flag, and separate observation maps and
action type lists for each role. Observation maps are keyed by actor ID.
In JSON those keys are strings. Pass each policy its own observation and
action results.

The role-specific data and action parameters are described in [Nations](nations.md),
[settlement observations](settlement_observations.md) and
[settlement decisions](settlement_decisions.md). Rust checks action legality
against the world at execution time.

## Decision candidates V1

Send `{"op":"reset","seed":2026,"decision_contract":{"version":1}}` to
enable the candidate contract with the default limit of four commands per
actor. Add `"command_limit":5` to the nested object to change the limit for
the episode. The opening state and subsequent states include the effective
limit and the candidate groups. The groups are keyed by actor ID.

```json
{
  "version": 1,
  "command_limit": 4,
  "settlements": {
    "0": {
      "construct": [
        {"building_type": "mill", "sites": [2], "limit_group": "mills"},
        {"building_type": "plantation", "sites": [1, 2], "limit_group": null}
      ],
      "construction_limits": {"mills": 1}
    }
  },
  "nations": {"0": {"subsidize": {"settlement_ids": [0, 1], "gold_max": 10}}}
}
```

In this example, a settlement can build a plantation on sites 1 and 2, and
can build one mill on site 2. Site indices refer to its opening observation's
`territory` array. Selecting plantation on site 1 resolves to a `construct`
command with the coordinates of `territory[1]`. Selecting subsidy recipient
1 and gold 2 resolves to `{"type":"subsidize","settlement_id":1,"gold":2,"resources":{}}`.

A text policy can batch its choices as
`{"kind":"selections","selections":[{"type":"construct","building_type":"plantation","site":1},{"type":"stop"}]}`.
A numeric policy selects an index from each current domain. Both adapters
resolve the choices in order, updating the options for the next command.
Construction reserves a site and consumes any shared construction allowance.
Subsidies reserve gold from the opening treasury. STOP preserves the commands
already selected. STOP at the start leaves the actor idle.

## Turn batch

A `TurnRequest` carries the observed turn and a decision list for each role.
Provide both lists. An empty list leaves that role idle. Each actor may
submit one decision, with actions in the order the actor wants them executed.
Here is a request for the first turn.

```json
{
  "turn": 0,
  "nation_decisions": [
    { "nation_id": 0, "actions": [
      { "type": "subsidize", "settlement_id": 0, "gold": 3, "resources": {} }
    ] }
  ],
  "settlement_decisions": [
    { "settlement_id": 0, "actions": [
      { "type": "clear_market_offers" }
    ] }
  ]
}
```

Rust validates the entire batch before advancing the turn. It runs the
nation phase before settlement decisions, visits actors in ascending ID order
within each role, and processes each actor's actions in list order.
For example, a settlement can submit a caravan order based on the opening
snapshot and fund it with a subsidy applied earlier in the same turn.

## Results and errors

A `TurnResponse` contains the next `state`, separate `nation_decisions`
and `settlement_decisions` results, and `lifecycle` with settlement ownership
changes and extinct nation IDs. Each action result has a zero-based `index`,
an action `kind` and an `outcome` with an applied effect or a rejection reason.
A rejection of an individual action leaves that action unapplied and the
turn continues.

A stale turn, duplicate or unknown actor, packet exceeding the configured
V1 command limit, or failed simulation preflight
returns a `TurnError` without advancing the turn. The final state is returned
with `episode_ended` set to true. Start a new episode with `reset` before
submitting more decisions.

See the [Rust–Python environment](rust_python_environment.md) for the JSONL
envelopes and CLI entry points.
