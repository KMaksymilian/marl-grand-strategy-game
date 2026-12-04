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

A stale turn, duplicate or unknown actor, or failed simulation preflight
returns a `TurnError` without advancing the turn. The final state is returned
with `episode_ended` set to true. Start a new episode with `reset` before
submitting more decisions.

See the [Rust–Python environment](rust_python_environment.md) for the JSONL
envelopes and CLI entry points.
