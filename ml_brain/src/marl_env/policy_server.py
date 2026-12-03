"""Answer the game window's turn states with settlement decisions.

The window owns the simulation and sends one turn state per line (the turn
contract's state, with local observations per settlement). Each line is
answered with one turn request: every settlement's policy sees only its own
observation. Errors are answered with ``{"error": ...}`` and the server goes
on with the next line.
"""

import argparse
import json
import sys
from collections.abc import Callable
from typing import IO

from .policies import FixedRulePolicy, SettlementPolicy, ShortageAwarePolicy

_TURN_CONTRACT_VERSION = 1


class IdlePolicy:
    """Takes no actions: the world runs on its own."""

    def actions(self, observation):
        return []


POLICIES: dict[str, Callable[[], SettlementPolicy]] = {
    "idle": IdlePolicy,
    "fixed-rule": FixedRulePolicy,
    "shortage-aware": ShortageAwarePolicy,
}


class PolicyServer:
    """One policy instance per settlement, created when it is first seen."""

    def __init__(self, make_policy: Callable[[], SettlementPolicy]):
        self._make_policy = make_policy
        self._policies: dict[int, SettlementPolicy] = {}

    def answer(self, state: dict) -> dict:
        if state.get("version") != _TURN_CONTRACT_VERSION:
            raise ValueError(f"unsupported turn contract version {state.get('version')}")
        decisions = []
        for key, observation in sorted(state["observations"].items(), key=lambda item: int(item[0])):
            settlement_id = int(key)
            policy = self._policies.get(settlement_id)
            if policy is None:
                policy = self._policies[settlement_id] = self._make_policy()
            actions = [dict(action) for action in policy.actions(observation)]
            if actions:
                decisions.append({"settlement_id": settlement_id, "actions": actions})
        return {"version": _TURN_CONTRACT_VERSION, "turn": state["turn"], "decisions": decisions}

    def serve(self, source: IO[str], sink: IO[str]) -> None:
        for line in source:
            if not line.strip():
                continue
            try:
                reply = self.answer(json.loads(line))
            except Exception as error:  # Reported to the window, which shows it.
                reply = {"error": f"{type(error).__name__}: {error}"}
            sink.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sink.flush()


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", choices=sorted(POLICIES), default="shortage-aware")
    options = parser.parse_args(arguments)
    PolicyServer(POLICIES[options.policy]).serve(sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
