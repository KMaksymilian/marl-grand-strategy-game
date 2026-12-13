# 0007 - Shared turn contract for policy runners

Status: accepted.

## Context

The policy runner needs observations and outcomes for nations and settlements
from the same episode. Maintaining two wire protocols left the settlement-only
pilot on a separate execution path.

## Decision

- Expose one turn contract with actor-specific observations, decisions and
  outcomes for nations and settlements. Both roles decide from one opening
  state and submit their actions together.
- Keep scenario loading and JSONL exchange in the Rust `simulation_bridge`
  binary. Keep turn validation, phase order and world mutations in the
  simulation.
- Use the same CLI and bridge for reference agents and model agents. Verify
  the boundary with reference policies for both roles and a fixed seed.
- Preserve journal format and provenance checks as separate concerns.
  Existing artifacts use the runner and binary from their recorded revision
  for exact replay.

## Decision candidates V1

- An episode opts in at reset using `decision_contract.version = 1`. Rust
  stores `command_limit` for that episode and defaults it to 4. A limit of
  zero permits abstention. Reset requests without this object retain the
  existing contract.
- The bridge returns actor-specific candidate groups in the opening and each
  closing state. Groups describe dependent parameter domains, using indices
  into the same actor's territory for construction and an integer range for
  gold subsidies. Candidate identifiers apply to the actor, its opening
  observation and the selections already made for its current packet.
- The text and numeric adapters resolve selections through the same candidate
  logic. Each construction removes its site from later options and consumes
  any shared construction allowance. Each subsidy reserves its gold from the
  opening treasury. Rust resolves the submitted commands in the usual phase
  order and rejects overlong packets before executing the turn.
- Extend the candidate groups with explicit enumeration and range domains
  for more action types. Retain the existing `TurnRequest` when adding
  candidates. Change the candidate contract version when changing identifier
  semantics or the meaning of an existing domain.
- Replay uses the version and limit in the recorded opening and verifies the
  recorded request and result. Older journals retain their original format
  and binary provenance checks.

See the [turn contract](../architecture/implementation/turn_contract.md) and
[Rust–Python environment](../architecture/implementation/rust_python_environment.md).
