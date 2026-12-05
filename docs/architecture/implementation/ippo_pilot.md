# IPPO pilot

Historical notes for the retired settlement-only pilot. See the
[ML Brains CLI guide](../../planning/ml-brains/cli.md) for active policy runs.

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

## Recorded pilot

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
