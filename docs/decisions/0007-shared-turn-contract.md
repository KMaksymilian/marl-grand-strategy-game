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

See the [turn contract](../architecture/implementation/turn_contract.md) and
[Rust–Python environment](../architecture/implementation/rust_python_environment.md).
