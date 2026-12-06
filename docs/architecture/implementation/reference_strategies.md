# Reference settlement strategies

Historical notes for the retired settlement-only runner. The active
[reference smoke test](rust_python_environment.md#python-entry-points)
uses policies for nations and settlements on the shared turn contract.

The `SettlementPolicy` interface accepts one local settlement observation and
returns an ordered list of Rust actions. The session runner submits one
joint batch per turn through the same environment used by learned policies.
Actions are checked by Rust at execution time.

- `FixedRulePolicy` staffs buildings in ID order, chooses their first recipe,
  reserves a stock buffer and uses a fixed price and purchasing schedule.
- `ShortageAwarePolicy` ranks production by local shortages, budgets workers
  and inputs, and prefers recently observed compatible market offers. It
  explores an unobserved or stale partner periodically to refresh information.

Both policies control existing buildings and caravans. The policies leave
construction choices outside this first baseline. Prices, reserve sizes and
exploration intervals are baseline parameters, shared across scenarios.

## Run a full episode

From the repository root, use the compiled settlement bridge.

```powershell
$env:PYTHONPATH = "ml_brain/src"
python -m marl_env.reference_run --bridge target/release/settlement_bridge.exe --policy fixed --seed 2026
python -m marl_env.reference_run --bridge target/release/settlement_bridge.exe --policy shortage --seed 2026
```

In POSIX shells use `export PYTHONPATH=ml_brain/src` and omit the `.exe` suffix.
Use `--scenario` to select a different configuration. The runner reports
need fulfillment, fixed-basket fulfillment, shortages, population, actual
market executions and action rejections. The separate `trade_received` totals
include unsold stock returned from the market and can exceed actual sales.

On the current two-settlement reference map both policies order and settle
a grain delivery without the scripted opening decisions. Over the full
500 turns both eventually exhaust wood, which the scenario does not produce.
Treat this as a bridge and trade check. Use scenarios with sustainable supply
and distinct settings for policy evaluation.
