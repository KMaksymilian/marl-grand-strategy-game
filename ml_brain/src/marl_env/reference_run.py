"""Run a reference, custom Python, or HTTP policy through one headless episode."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean

from .environment import SettlementEnvironment
from .metrics import shrinking_basket_warnings, summarize_turn
from .model_api import HttpPolicy, PolicyError, load_custom_policy
from .policies import FixedRulePolicy, SettlementPolicy, ShortageAwarePolicy


def run_episode(
    environment: SettlementEnvironment,
    policy: SettlementPolicy,
    seed: int | None = None,
) -> dict:
    """Run one complete episode and summarize the shared evaluation metrics."""
    initial = before = environment.reset(seed)
    rewards = []
    fixed_scores = []
    shortage_turns = 0
    shrink_warnings = 0
    market_units = Counter()
    received = Counter()
    previous = None

    while not environment.episode_ended:
        actions = {agent_id: policy.actions(observation) for agent_id, observation in before.items()}
        turn = environment.step(actions)
        metrics = summarize_turn(initial, before, turn.observations, turn.outcomes)
        rewards.append(metrics.reward)
        fixed_scores.append(mean(row.fixed_basket_fulfillment for row in metrics.settlements.values()))
        for row in metrics.settlements.values():
            shortage_turns += row.shortage
            market_units.update(row.market_trade_units)
            received.update(row.trade_received)
        if previous is not None:
            shrink_warnings += len(shrinking_basket_warnings(previous, metrics))
        previous, before = metrics, turn.observations

    attempts = environment.attempted_actions
    rejected = environment.rejected_actions
    return {
        "turns": len(rewards),
        "settlements": list(environment.agent_ids),
        "mean_reward": mean(rewards),
        "mean_fixed_basket_fulfillment": mean(fixed_scores),
        "settlement_turns_with_shortages": shortage_turns,
        "shrinking_basket_warnings": shrink_warnings,
        "market_trade_units_by_material": dict(market_units),
        "trade_received_units_including_unsold_stock": dict(received),
        "initial_population": {key: value["population"] for key, value in initial.items()},
        "final_population": {key: value["population"] for key, value in before.items()},
        "attempted_actions": attempts,
        "rejected_actions": rejected,
        "rejection_rate": rejected / attempts if attempts else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/reference-trade.toml"))
    policies = parser.add_mutually_exclusive_group(required=True)
    policies.add_argument("--policy", choices=("fixed", "shortage"))
    policies.add_argument("--factory", help="Importable Python policy factory as module:name")
    policies.add_argument("--api-url", help="External policy endpoint")
    parser.add_argument("--factory-options", help="JSON object of factory keyword options")
    parser.add_argument("--api-token-env", help="Environment variable holding the API token")
    parser.add_argument("--api-timeout", type=float, default=5.0)
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    if args.factory_options is not None and args.factory is None:
        parser.error("--factory-options requires --factory")
    if args.api_token_env is not None and args.api_url is None:
        parser.error("--api-token-env requires --api-url")
    try:
        if args.factory is not None:
            options = {} if args.factory_options is None else json.loads(args.factory_options)
            if not isinstance(options, dict):
                raise ValueError("--factory-options must be a JSON object")
            policy = load_custom_policy(args.factory, options)
            name = args.factory
        elif args.api_url is not None:
            policy = HttpPolicy(args.api_url, timeout=args.api_timeout, token_env=args.api_token_env)
            name = "http"
        else:
            policy = FixedRulePolicy() if args.policy == "fixed" else ShortageAwarePolicy()
            name = args.policy
        with SettlementEnvironment(args.bridge, args.scenario) as environment:
            summary = run_episode(environment, policy, args.seed)
    except (ImportError, AttributeError, OSError, TypeError, ValueError, PolicyError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps({"policy": name, **summary}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
