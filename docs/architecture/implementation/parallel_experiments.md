# Parallel ML experiments

The simulation runs in Rust processes on the CPU. Each process owns one world.
PyTorch batches actor and critic inference and PPO updates on the chosen device.
Training jobs have independent initialization seeds. Within a job, independent
worlds generate rollouts concurrently. The training budget counts world turns
summed across the worlds. A rollout length counts rounds per world.

## Setup

Build the release bridge from the repository root:

```text
cargo build --locked --release -p simulation_core --bin settlement_bridge
```

In a Python 3.13 environment install either the CPU build or the CUDA build of
PyTorch. For a CUDA 13-compatible NVIDIA driver:

```text
python -m pip install -r ml_brain/src/requirements.txt --index-url https://download.pytorch.org/whl/cu130
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

For CPU use the index at `https://download.pytorch.org/whl/cpu`.
Put `ml_brain/src` on `PYTHONPATH` and run the commands below from the
repository root. On Windows append `.exe` to the bridge path.

## Run a pilot

```text
python -m marl_env.experiment --protocol scenarios/experiments/parallel-pilot.toml train --bridge target/release/settlement_bridge --output .local/parallel-pilot --device cpu --environments 4 --rollout-steps 64
python -m marl_env.experiment --protocol scenarios/experiments/parallel-pilot.toml evaluate --bridge target/release/settlement_bridge --output .local/parallel-pilot/evaluation --device cpu --workers-per-device 4
python -m marl_env.experiment --protocol scenarios/experiments/parallel-pilot.toml validate .local/parallel-pilot/evaluation
python -m pip install -r ml_brain/src/requirements-report.txt
python -m marl_env.experiment_report --protocol scenarios/experiments/parallel-pilot.toml --artifacts .local/parallel-pilot/evaluation --output .local/parallel-pilot/report
```

Training resumes at job granularity when invoked again with the same inputs.
Verified completed jobs are skipped. A failed or interrupted job starts from its
original seed in a fresh attempt and retains the previous logs. Use a new
protocol checkpoint path and output directory for a fresh series.

Use explicit `--device cuda:0` to require CUDA. On a multi-GPU machine, repeat
the flag with a distinct index for each card. Start with one job per GPU, then
measure before increasing `--workers-per-device`. Use `--device auto` to
choose CUDA when available. CPU is the measured faster setting on this
two-settlement workload and the default for frozen-policy evaluation.

The pilot runs three training seeds per model and schedules 20 test seeds at
500 turns each. The authored map retains the same layout for all seeds.
It exercises the workflow and permits controlled comparisons on that map.
Scenario diversity and the B1 benchmark are separate from this pilot.

## Pilot measurements

The Windows pilot at revision `cd26826` used PyTorch 2.12.0+cu130 and an
NVIDIA RTX 4070 Ti SUPER. Each of six independent training jobs ran
2,048 world turns over four parallel Rust worlds. End-to-end training took
102.9 seconds on CUDA and 39.6 seconds in a separate CPU series with the same
budget and seeds. Both timings include Python startup, bridge traffic, and
training artifact writes. The CUDA checkpoints were evaluated across 160
500-turn episodes on CPU with four workers in 76.6 seconds.

| Policy | Episodes | Mean reward | Fixed-basket fulfillment | Mean rejection rate |
|---|---:|---:|---:|---:|
| Fixed-rule | 20 | 0.730 | 0.284 | 0% |
| Shortage-aware | 20 | 0.732 | 0.278 | 0% |
| IPPO | 60 | 0.603 | 0.357 | 11.1% |
| MAPPO | 60 | 0.603 | 0.357 | 1.5% |

Both reference policies traded beer and bread. The learned policies recorded
zero market-traded units. The fixed layout and short training budget limit
comparisons to this pilot. Retain the fixed-basket metric alongside reward to
track changes to the set of needs a settlement has to meet.

The release bridge benchmark measured approximately 1,643 turns/s for the
two-settlement pilot and 163 turns/s for a synthetic 20-settlement world.
These bridge measurements include JSON transport and exclude model inference.

For custom models, see [Model policy API](model_policy_api.md).
