# Python policies and evaluation

The Python module runs policies against the headless Rust engine. A policy
chooses commands from one settlement's local observation. The engine executes
the joint turn and reports which commands it accepted or rejected.

## Run a comparison

Use Python 3.13 and the release `settlement_bridge` binary. From the repository
root, put `ml_brain/src` on `PYTHONPATH`. For example, on PowerShell:

```powershell
$env:PYTHONPATH = "ml_brain/src"
$bridge = "target/release/settlement_bridge.exe"
cargo build --locked --release -p simulation_core --bin settlement_bridge
python -m marl_env.experiment --protocol scenarios/experiments/parallel-pilot.toml --strategy fixed-rule evaluate --bridge $bridge --output .local/evaluation --trace
python -m marl_env.experiment_report --protocol scenarios/experiments/parallel-pilot.toml --strategy fixed-rule --artifacts .local/evaluation --output .local/report
```

On Linux use `export PYTHONPATH=ml_brain/src` and the executable without
`.exe`. Open `.local/report/report.html` in a browser. The HTML, comparison
CSV, and example JSON work with the Python standard library. Install
`ml_brain/src/requirements-report.txt` to also export PNG figures.

Use the protocol TOML to choose the scenario, turn limit, seeds and strategies.
The same schedule supports `kind = "baseline"` (`fixed-rule` or
`shortage-aware`), `"checkpoint"` (IPPO or MAPPO), `"python"`, `"http"`, and
`"llm"`. Use the same selection and split when evaluating and reporting.
`plan` lists the runs before execution. Evaluation skips completed runs whose
artifacts and provenance still match.

## Add a Python policy

Implement `actions(observation)` on a class and expose a factory in an
importable module. Treat the observation as read-only. The factory can be a
class constructor, and the runner creates a new instance for each episode.

```python
class SavingsPolicy:
    def __init__(self, floor=200):
        self.floor = floor

    def actions(self, observation):
        if observation["gold"] < self.floor:
            return [{"type": "clear_market_offers"}]
        return []
```

```toml
[[strategies]]
id = "savings"
kind = "python"
factory = "my_policies:SavingsPolicy"
options = { floor = 200 }
```

Put the directory containing `my_policies.py` on `PYTHONPATH`.
`SettlementPolicy` is available from `marl_env`. An actor that supports
batched inference may also implement `actions_batch(observations_by_id)`.
Batch processing must apply the policy independently to each observation.
Use `SettlementEnvironment.reset(seed)` and `step(actions_by_settlement)`
directly for custom training. The built-in training commands use shared PPO
with parallel Rust worlds and batched inference and updates on CPU or CUDA.

For an existing policy service, set `kind = "http"` with
`options = { url = "https://service.example/policy" }`. It accepts a POST
with `{"version":1,"observation":{...}}` and responds with
`{"version":1,"actions":[...]}`. The optional `token_env` and `timeout`
settings control authentication and the request timeout.

## Evaluate a language model

```toml
[[strategies]]
id = "language-model"
kind = "llm"

[strategies.options]
endpoint = "https://api.openai.com/v1/chat/completions"
model = "YOUR_MODEL_ID"
token_env = "MODEL_API_KEY"
timeout = 15.0
max_calls = 20
max_output_tokens = 512
instructions = "Prioritize shortages and trade surplus goods."
```

Choose a Chat Completions-compatible endpoint and a model that supports JSON
object output and `max_completion_tokens`. Set the key through the named
environment variable. For a cost estimate in USD, set both
`input_cost_per_million` and `output_cost_per_million` for the provider and
model in use. Token counts are taken from the provider response when available.
[Chat Completions API reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

`max_calls` counts attempted requests across all settlements within one
episode. The evaluation schedule determines how many episodes use that limit.
Each request receives one local observation. API errors, malformed replies,
and exhausted budgets count separately and produce a pass for that settlement.
Well-formed but illegal game commands count as Rust rejections. An LLM episode
always records a decision trace. Use `--trace` to record other strategies too.

## Read and replay the results

Each completed run contains `metrics.csv` and `metadata.json` with the run's
seeds, scenario, input fingerprints and checksums. A traced run also contains
`decisions.jsonl` with actions, outcomes, and policy telemetry. To verify a
trace, use the same protocol and the directory for one run:

```powershell
python -m marl_env.experiment --protocol path/to/protocol.toml replay .local/evaluation/run-ID --bridge $bridge
```

Replay submits the recorded actions to the engine and checks the outcomes
and turn metrics. It uses no model calls. The report separates shared reward
from active and fixed-basket needs fulfillment, shows trade in storage units,
and reports population, action rejections, inference time, API errors, and
available token usage and cost. Sample standard deviation describes the
scheduled runs. It can include multiple runs from the same checkpoint or map.

## Run the tests

Set `SETTLEMENT_BRIDGE` to the release binary and run
`python -m unittest discover -s ml_brain/tests -v`. The checkpoint and PPO
tests require `ml_brain/src/requirements.txt`. Language-model tests use
fixture replies.
