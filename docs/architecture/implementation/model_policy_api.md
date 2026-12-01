# Model policy API

A settlement policy receives one local observation and returns a list of ordered
settlement commands. The Rust bridge validates commands and reports domain
rejections. An empty list passes the turn for that settlement.

## IPPO and MAPPO checkpoints

After calling `SettlementEnvironment.reset()`, load either PPO checkpoint with
`load_checkpoint_policy(checkpoint, environment)`. The policy validates the
checkpoint version, observation feature order, preprocessing, and action
encoding. It loads a frozen actor on the CPU by default. Pass `device="cuda"` to
run the same actor on a CUDA-enabled PyTorch installation or `device="auto"` to
select CUDA when available. `actions_batch(observations)` runs a single model
forward pass for the batch. Each actor input contains only one local
observation.

## Custom policies

Expose a factory in an importable Python module. It may accept keyword options
and must return an object with an `actions(observation)` method. For example:

```python
class SavingsPolicy:
    def __init__(self, floor):
        self.floor = floor

    def actions(self, observation):
        if observation["gold"] < self.floor:
            return [{"type": "clear_market_offers"}]
        return []


def build_policy(floor=100):
    return SavingsPolicy(floor)
```

Load this policy with
`load_custom_policy("my_package.my_module:build_policy", {"floor": 200})`.
The policy may use its own model, preprocessing, and inference device. A runner
can create a new policy for each episode to isolate state between runs.

## External policy endpoints

`HttpPolicy(url, timeout=5.0, token_env="MGS_MODEL_API_TOKEN")` implements the
same policy interface. It sends a JSON POST for each local observation:

```json
{"version":1,"observation":{"population":100}}
```

The actual observation contains the full local fields from the turn contract.
The endpoint returns the version and ordered action objects:

```json
{"version":1,"actions":[{"type":"clear_market_offers"}]}
```

When `token_env` is set, the adapter reads the token from that environment
variable and sends it as a bearer token. Use HTTPS for authenticated remote
endpoints. Transport errors and invalid responses raise `PolicyError`, so a
failed endpoint can be distinguished from an intentional empty action list.

To try a policy for one episode, put `ml_brain/src` on `PYTHONPATH` and run:

```text
python -m marl_env.reference_run --bridge target/release/settlement_bridge --scenario scenarios/ippo-pilot.toml --factory my_package.my_module:build_policy
python -m marl_env.reference_run --bridge target/release/settlement_bridge --scenario scenarios/ippo-pilot.toml --api-url https://model.example/policy --api-token-env MGS_MODEL_API_TOKEN
```

For a custom trainer, use `SettlementEnvironment.reset(seed)` and
`step(actions_by_settlement)` to collect local observations and action
outcomes. The trainer owns its tensor encoding, weights, and optimization.
