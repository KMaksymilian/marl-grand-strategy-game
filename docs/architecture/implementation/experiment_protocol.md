# Experiment protocol and artifacts

Historical notes for the retired settlement-only pilot. See the
[ML Brains CLI guide](../../planning/ml-brains/cli.md) for active experiments.

`scenarios/experiments/reference.toml` describes the evaluation matrix for the
fixed-rule and shortage-aware policies, IPPO, and MAPPO. A protocol defines the
scenario paths, episode horizon, training budget, independent model training
seeds, and disjoint train, validation and test seeds for scenarios.

The planner enumerates one run per scenario, strategy, and evaluation seed.
Learned strategies also enumerate one run per independent training seed.
Checkpoint entries describe the intended artifacts of training. A plan alone
does not train or run a policy. Keep held-out test seeds out of tuning.

## Plan and validate

From the repository root, expose the package and inspect the test matrix.

```powershell
$env:PYTHONPATH = "ml_brain/src"
python -m marl_env.experiment --protocol scenarios/experiments/reference.toml plan
python -m marl_env.experiment --protocol scenarios/experiments/reference.toml --strategy fixed-rule plan
python -m marl_env.experiment --protocol scenarios/experiments/reference.toml validate ml_brain/runs
```

In POSIX shells use `export PYTHONPATH=ml_brain/src`. Select validation runs
with `--split validation`. An explicit `--strategy` can be repeated to plan or
verify a subset. Without it, validation expects every run in the selected split.

A policy runner calls `record_episode(bridge_path, output_directory, protocol,
run, runtime, choose_actions)` with a policy callback that receives one local
observation at a time. For a learned strategy the caller loads the checkpoint
specified by the chosen run before creating the callback. A writer can also be
used directly when a runner already collects `TurnMetrics`.

## Published results

Each completed run has a directory containing `metrics.csv` and
`metadata.json`. The CSV contains a record per turn, settlement, metric and
material where applicable. Material amounts remain in inventory units.
The metadata links the run to the protocol and scenario content hashes,
strategy, checkpoint and its hash when applicable, evaluation seed, training
seed when applicable, horizon, revision, dependency versions, and machine
information. A checksum covers the metrics file.

The writer publishes a run after recording its complete horizon. The validator
raises a failing CLI exit status for missing runs, incomplete output or a
mismatch with the current protocol. Do not mix artifacts from different
configurations when producing comparison tables.
