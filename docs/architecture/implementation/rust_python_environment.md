# Rust–Python environment for ML Brains

The [simulation bridge](../../../core/src/bin/simulation_bridge.rs) is a
persistent Rust subprocess. It loads a headless scenario and exposes the
[turn contract](turn_contract.md) to Python over standard input and output.
The name `simulation_bridge` reflects its scope across nations and
settlements. Rust owns game state, turn order and action validation.

## JSON Lines

The subprocess takes the scenario path as its only argument. Each request
is one JSON object on one line. `reset` loads a fresh episode and returns the
opening state. The optional seed overrides the scenario seed for a generated
map. Authored maps retain their layout. The [standalone headless runner](headless_scenarios.md)
can use scripted `opening_decisions`. Bridge clients supply the first batch.

```jsonl
{"op":"reset","seed":2026}
{"op":"step","request":{"turn":0,"nation_decisions":[],"settlement_decisions":[]}}
```

`step` advances the live episode by one turn and returns the next state and
both roles' results. Response envelopes are `{"ok":true,"result":...}` or
`{"ok":false,"error":...}`, with `code`, `message` and `turn` in the error.

## Python entry points

The Python implementation is in the top-level
[`ml_brain`](../../../ml_brain) package.

| File | Responsibility |
| --- | --- |
| [`__init__.py`](../../../ml_brain/__init__.py) | Public Python imports |
| [`__main__.py`](../../../ml_brain/__main__.py) | `python -m ml_brain` commands `run`, `compare` and `replay` |
| [`orchestrator.py`](../../../ml_brain/orchestrator.py) | Episode lifecycle and collection of both roles' decisions before each step |
| [`environment.py`](../../../ml_brain/environment.py) and [`contracts.py`](../../../ml_brain/contracts.py) | Subprocess exchange and Python types for observations, decisions and results |
| [`policies/`](../../../ml_brain/policies) | Agent interfaces, assignment, decision codec and reference agents for both roles |
| [`backends/`](../../../ml_brain/backends) | Model inference through Falcon or OpenAI Responses |
| [`episodes/`](../../../ml_brain/episodes) | Comparison, metrics, journal and replay |

Build the binary and run the reference smoke test from the repository root.

```powershell
cargo build -p simulation_core --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -p test_brains_smoke.py
```

In POSIX shells, export `SIMULATION_BRIDGE` and omit the `.exe` suffix.
The smoke test uses a fixed seed and both reference policies with the real
Rust process. See the [CLI guide](../../planning/ml-brains/cli.md) for running,
comparing and replaying episodes.
