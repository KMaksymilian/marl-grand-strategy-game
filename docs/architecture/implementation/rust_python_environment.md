# Rust–Python settlement environment

The bridge is a persistent Rust subprocess. Each JSON Lines request from Python
gets one response. It uses the
[settlement turn contract v1](settlement_turn_contract.md) and the existing
[headless scenario loader](headless_scenarios.md).

## Run and test

Build the binary and expose the Python package from the repository root.
The adapter and benchmark use the Python standard library (3.11 or later).

```powershell
cargo build --release -p simulation_core --bin settlement_bridge
$env:PYTHONPATH = "ml_brain/src"
$env:SETTLEMENT_BRIDGE = "target/release/settlement_bridge.exe"
python -m unittest discover -s ml_brain/tests -v
python -m marl_env.benchmark --bridge $env:SETTLEMENT_BRIDGE
```

In a POSIX shell, export the same variables and use
`target/release/settlement_bridge` as the executable path.

## Policy interface

```python
from marl_env import SettlementEnvironment

with SettlementEnvironment("target/release/settlement_bridge.exe",
                           "scenarios/reference-trade.toml") as env:
    observations = env.reset(seed=2026)
    settlement_id = env.agent_ids[0]
    features = env.encode_observation(observations[settlement_id])
    result = env.step({settlement_id: [{"type": "clear_market_offers"}]})
    print(result.turn, result.outcomes, result.rejection_rate)
```

- `reset(seed)` reloads the scenario in the same process, clears episode
  counters, and returns turn-zero observations keyed by integer settlement ID.
  A seed override changes generated maps. Authored maps retain their fixed
  layout. Opening decisions in TOML are scripts for the standalone CLI.
  Bridge users supply their own first batch.
- `step(actions)` takes a mapping of settlement IDs to ordered sequences of
  Rust action objects. An omitted agent takes no new action. Each call advances
  one turn, with the turn limit reported as `episode_ended`. Further steps
  require a reset.
- `action_types` exposes the full contract. Rust validates submitted actions
  and returns each applied or rejected outcome. `TurnResult` reports per-turn
  attempts, rejections and the rejection rate (zero for a no-op batch).
  The environment exposes cumulative attempt and rejection counts.
  Invalid request syntax or an invalid batch raises `BridgeError` without
  advancing the turn.
- The caller distributes each policy's own observation and outcomes. Raw
  observations preserve IDs, known markets and the turn each market was observed.
  The optional flat feature vector describes one observation, with its order
  named in `feature_names`. Material columns follow a sorted scenario catalog
  and stay fixed for the episode. Material quantities retain inventory units.
  Policies can use the raw records for targets, offers and construction sites.
- The [cooperative objective](marl_objective.md) defines the shared reward and
  metrics. In particular, execution volume is counted once at the host market,
  separately from cargo returned to the buyer.

## Bridge benchmark

The benchmark reuses the process across an episode and sends one market command
per settlement per turn. It excludes process startup, reset, and warmup. It
includes simulation, observation construction, JSON serialization, pipe
transfer, and decoding in Python. The larger scenario is synthetic, with
20 settlements and the same catalogs as the reference. It does not represent
the B1 engine benchmark or a training workload with model inference.

Single release run on Windows with Ryzen 9 7950X, Rust 1.96.1, and Python 3.13.5.
Each scenario used 25 warmup turns and 300 timed turns.

| Settlements | Turns/s | Median request | Median response |
| ---: | ---: | ---: | ---: |
| 2 | 1,932.4 | 189 B | 26,958 B |
| 20 | 111.7 | 1,333 B | 303,650 B |

Use the persistent subprocess for initial training. It needs one Cargo binary
and works without Python native extensions. Responses grow with the number of
agents and include repeated catalog and territory data. Measure the actual
training workload before deciding whether a compact observation payload or an
in-process adapter is warranted.
