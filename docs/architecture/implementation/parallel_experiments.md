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
python -m marl_env.experiment --protocol scenarios/experiments/parallel-pilot.toml train --bridge target/release/settlement_bridge --output .local/parallel-pilot --device auto --environments 4 --rollout-steps 64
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
measure before increasing `--workers-per-device`. The two-settlement pilot has
little GPU work per bridge call. CPU is a useful baseline for latency and the
default for frozen-policy evaluation.

The pilot runs three training seeds per model and schedules 20 test seeds at
500 turns each. The authored map retains the same layout for all seeds.
It exercises the workflow and permits controlled comparisons on that map.
Scenario diversity and the B1 benchmark are separate from this pilot.

For custom models, see [Model policy API](model_policy_api.md).
