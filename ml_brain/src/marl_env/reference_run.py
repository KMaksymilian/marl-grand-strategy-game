"""Run a reference, custom Python, or HTTP policy through one headless episode."""

import argparse
import json
from pathlib import Path

from .environment import SettlementEnvironment
from .episode import Episode
from .model_api import HttpPolicy, PolicyError, load_custom_policy
from .policies import FixedRulePolicy, ShortageAwarePolicy
from .policy import SettlementPolicy


def run_episode(
    environment: SettlementEnvironment,
    policy: SettlementPolicy,
    seed: int | None = None,
) -> dict:
    """Run one complete episode and summarize the shared evaluation metrics."""
    episode = Episode(environment, seed)
    for _ in episode.play(policy):
        pass
    return episode.summary()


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
