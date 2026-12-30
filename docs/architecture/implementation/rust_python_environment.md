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
| [`orchestrator.py`](../../../ml_brain/connection/orchestrator.py) | Episode lifecycle and collection of both roles' decisions before each step |
| [`environment.py`](../../../ml_brain/connection/environment.py) and [`contracts.py`](../../../ml_brain/connection/contracts.py) | Subprocess exchange and Python types for observations, decisions and results |
| [`policies/`](../../../ml_brain/policies) | Agent interfaces, assignment, legal choices and reference agents for both roles |
| [`backends/`](../../../ml_brain/backends) | Model providers, inference and provider-specific connections |
| [`encoding/`](../../../ml_brain/encoding) | Shared actor context, language model prompts and structured replies, and numeric RL features |
| [`strategies/`](../../../ml_brain/strategies) | Sequential candidate selection for model-backed agents |
| [`evaluation/`](../../../ml_brain/evaluation) | Paired comparisons, turn metrics, journal and replay |
| [`training/`](../../../ml_brain/training) | RL episodes, rewards, learner ownership, diagnostics and training runs |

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

## Numeric decisions for reinforcement learning

Import `RLAgent` from `ml_brain` and register `RLAgent(select)` in
`EpisodeOrchestrator`'s `nation_agents` or `settlement_agents` mapping.
The runner calls `select(observation, context, choices)`, where `choices`
is a tuple of ordinary turn choices. Return an integer index or an iterable
of finite scores with one score per choice. The largest score wins, with ties
resolved in favor of the lowest index.

Index `0` always means abstain. Other indices refer to concrete decisions,
including their parameters, for the current actor and turn. The adapter sorts
and deduplicates choices deterministically. Keep the corresponding choices
with any recorded indices because later turns may offer a different list.

The default candidates include preset tax rates and affordable subsidies
for nations, and worker allocations and recipes for settlements. To supply
different options, pass `candidates(observation, context)` as the
`candidates` keyword argument. The callback yields ordinary turn choices
and may include batches of actions. The Python decision codec checks the
shape and enabled action types. The Rust simulation validates the submitted
commands against its game rules.

For code that steps the environment directly, import `NumericActionSpace`
from `ml_brain`. Build it with `NumericActionSpace(observation, context)`,
read its `choices`, and pass a selected index or scores to `decode(selection)`
to recover the ordinary turn choice. Your model or experiment supplies
observation encoding, rewards and training.
