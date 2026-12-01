# IPPO and MAPPO pilots

IPPO shares actor and critic parameters between settlements. Both networks
receive the settlement's local feature vector, with signed `log1p` scaling.
Each global turn generates one transition per settlement with a shared
cooperative reward. Advantages are computed per settlement over time and stop
at episode boundaries. The trainer then uses clipped PPO updates on mini-batches.
See [PPO](https://arxiv.org/abs/1707.06347) and the
[cooperative reward and diagnostics](marl_objective.md).

## Run on CPU

From the repository root, with the CPU version of PyTorch installed:

```powershell
cargo build --release -p simulation_core --bin settlement_bridge
$env:PYTHONPATH = "ml_brain/src"
$env:SETTLEMENT_BRIDGE = "target/release/settlement_bridge.exe"
python -m pip install -r ml_brain/src/requirements.txt --index-url https://download.pytorch.org/whl/cpu
python -m marl_env.ippo --bridge $env:SETTLEMENT_BRIDGE --checkpoint ml_brain/runs/ippo-11.pt --log ml_brain/runs/train-11.jsonl train
python -m marl_env.ippo --bridge $env:SETTLEMENT_BRIDGE --checkpoint ml_brain/runs/ippo-11.pt --log ml_brain/runs/eval-11.jsonl evaluate
python -m unittest discover -s ml_brain/tests -v
```

In POSIX shells use exports and omit the `.exe` suffix. Choose fresh paths for
checkpoints and logs. Train accepts `--steps`, `--rollout-steps`, and `--seed`
after the subcommand. Both modes accept `--scenario` and `--scenario-seed`
before the subcommand.

The default two-settlement scenario renews wood and grain and has different
production options for beer and bread. It uses a fixed authored map and 500
turns. The model exposes 22 categorical choices across all Rust action kinds
and an explicit no-op. The choices use bounded parameter presets. Rust
validates every submitted command, including unavailable targets. The log
records selections, commands, results, rejection reasons, and reward metrics.
The checkpoint contains weights, model settings and the input and action
schema. Evaluation verifies both schemas, reloads the weights on CPU and
selects the highest-scoring action using the actor alone.

## Recorded IPPO pilot

Run on PyTorch 2.12.0 CPU with training seed 11, scenario seed 2026, 1,024
joint turns and eight PPO updates. Training submitted 1,965 commands and
recorded 186 rejections. Evaluation reloaded the checkpoint and ran the full
500-turn episode.

The greedy actor repeatedly selected the first recipe of an existing
building. It executed no trades and reached a mean reward of 0.690, the same
as the no-op run on this map. The fixed-rule and shortage-aware heuristic
runs reached 0.730 and 0.732. The trained policy is a check of the training and
evaluation path. The map and pilot budget are insufficient to establish
comparative performance.

## MAPPO and parallel rollouts

MAPPO uses the same local actor as IPPO. During training, the critic receives
the current settlement's features followed by the observations of every
settlement in that world, ordered by settlement ID. Inference uses only the
local actor. [MAPPO paper](https://proceedings.neurips.cc/paper_files/paper/2022/hash/9c1535a02f0ce079433344e14d910597-Abstract.html)

Each environment runs a separate Rust subprocess on the CPU. The trainer
steps the worlds concurrently and batches all their settlements for PyTorch
inference and updates on one device. Each rollout keeps a separate timeline
per settlement and world. Parallel worlds need the same observation schema
and settlement count.

Use the CUDA-enabled PyTorch build for NVIDIA GPUs. Install it in a separate
virtual environment if the current one uses CPU wheels. The following
PowerShell commands pin the PyTorch version used by the pilot.

```powershell
python -m pip install -r ml_brain/src/requirements.txt --index-url https://download.pytorch.org/whl/cu130
python -m marl_env.ippo --bridge $env:SETTLEMENT_BRIDGE --checkpoint ml_brain/runs/mappo-11.pt --log ml_brain/runs/mappo-train-11.jsonl train --algorithm mappo --device cuda --environments 2 --steps 1024 --rollout-steps 64 --rollout-seed 2026 --rollout-seed 2027
python -m marl_env.ippo --bridge $env:SETTLEMENT_BRIDGE --checkpoint ml_brain/runs/mappo-11.pt --log ml_brain/runs/mappo-eval-11.jsonl evaluate --device cpu
```

`--device auto` selects CUDA when available and otherwise uses CPU. Use
`cuda:N` to select an explicit GPU. `--steps` counts world transitions
across all environments and must be divisible by the number of environments.
`--rollout-steps` counts transitions per environment before each PPO update.
Repeat `--rollout-seed` to constrain the training episodes to a list of seeds.
Without that flag, every reset uses `--scenario-seed`. The start record
identifies the device, PyTorch version and environment count.

On the two-settlement pilot with two environments, both the CPU and CUDA
trainers completed 1,024 transitions and eight PPO updates. The CUDA run on
an RTX 4070 Ti SUPER took 15.3 seconds including process startup. The
corresponding CPU run took 5.5 seconds. These are single runs of a small
workload. Measure throughput again for the actual experiment configuration
before selecting a device or worker count.

The CUDA checkpoint reloaded on CPU for 500 turns. Its mean reward was
0.447, fixed-basket fulfillment was 0.461, and 397 of 1,000 attempted
commands were rejected. It recorded no market trade. These results verify
the training and inference path and motivate a longer pilot on varied maps.
