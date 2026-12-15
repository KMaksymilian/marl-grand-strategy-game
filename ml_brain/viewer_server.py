"""Answer the map viewer's turn states with ML Brains decisions, one JSON line each.

The viewer (``main_app --agents CONFIG``) owns the simulation and paces the
turns. For every turn it writes the shared turn state to stdin as one line and
reads back one turn request for nations and settlements; an error is answered
as ``{"error": "..."}``.

The configuration is a run configuration of ``python -m ml_brain run`` without
the scenario: ``version``, the timeouts, ``policy_seed``, ``[backends]``,
``[agents]`` and ``[assignment]``. The viewer chooses the world.
"""

import argparse
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
from time import monotonic
import tomllib
from typing import IO

from .__main__ import _Runtime
from .contracts import DecisionContext, JsonObject, TurnState, _decode_state
from .policies.agents import NationAgent, SettlementAgent
from .policies.assignment import AssignmentPolicy
from .policies.codec import DecisionCodec


@dataclass
class ViewerBrains:
    """Agents bound to the actors of each turn as the episode orchestrator binds them.

    Actors are asked one by one, nations first. An actor whose agent fails,
    answers invalidly or runs out of time abstains; the turn goes on.
    """

    assignments: AssignmentPolicy
    nation_agents: Mapping[str, NationAgent]
    settlement_agents: Mapping[str, SettlementAgent]
    policy_seed: int = 0
    actor_timeout_s: float = 30
    turn_decision_timeout_s: float = 600
    codec: DecisionCodec = field(default_factory=DecisionCodec)
    log: IO[str] = sys.stderr

    def answer(self, state: TurnState) -> JsonObject:
        """Collect the choices of every assigned actor into one turn request."""
        started = monotonic()
        turn_deadline = started + self.turn_decision_timeout_s
        decisions: dict[str, list[JsonObject]] = {"nation": [], "settlement": []}
        failed = 0
        for binding in self.assignments.resolve(state, self.policy_seed):
            if binding.role == "nation":
                agent = self.nation_agents[binding.agent_key]
                observation = state.nation_observations[binding.entity_id]
                action_types = state.nation_action_types
            else:
                agent = self.settlement_agents[binding.agent_key]
                observation = state.settlement_observations[binding.entity_id]
                action_types = state.settlement_action_types
            deadline = min(turn_deadline, monotonic() + self.actor_timeout_s)
            if monotonic() >= deadline:
                failed += 1
                continue
            context = DecisionContext(
                state.turn, binding.entity_id, binding.role, action_types, binding.policy_seed, deadline,
            )
            try:
                choice = self.codec.validate(agent.decide(observation, context), binding.role, action_types)
            except Exception as error:  # one actor's failure must not stop the turn
                failed += 1
                print(f"turn {state.turn}: {binding.role} {binding.entity_id} abstains: "
                      f"{type(error).__name__}: {error}", file=self.log)
                continue
            if choice["kind"] == "actions":
                decisions[binding.role].append(
                    {f"{binding.role}_id": binding.entity_id, "actions": list(choice["actions"])}
                )
        print(f"turn {state.turn}: {len(decisions['nation'])} nation and "
              f"{len(decisions['settlement'])} settlement decisions, {failed} failed, "
              f"{monotonic() - started:.1f} s", file=self.log)
        return {
            "turn": state.turn,
            "nation_decisions": decisions["nation"],
            "settlement_decisions": decisions["settlement"],
        }


def from_config(config: dict, cleanup: ExitStack) -> ViewerBrains:
    """The agents, assignment, policy seed and timeouts of a configuration."""
    runtime = _Runtime.from_config(config)
    assignments = AssignmentPolicy.from_config(config["assignment"])
    runtime.validate(assignments)
    agents = runtime.selected_agents(assignments)
    registries = runtime.build_agents(agents, runtime.build_backends(agents, cleanup))
    policy_seed = config.get("policy_seed", 0)
    if type(policy_seed) is not int:
        raise ValueError("policy_seed must be an integer")
    return ViewerBrains(
        assignments, registries["nation"], registries["settlement"], policy_seed,
        runtime.actor_timeout_s, runtime.turn_decision_timeout_s,
    )


def serve(brains: ViewerBrains, source: IO[str], sink: IO[str]) -> None:
    """Answer each state line with one reply line until the viewer closes the stream."""
    for line in source:
        if not line.strip():
            continue
        try:
            reply = brains.answer(_decode_state(json.loads(line)))
        except Exception as error:
            reply = {"error": f"{type(error).__name__}: {error}"}
        sink.write(json.dumps(reply, separators=(",", ":")) + "\n")
        sink.flush()


def main(argv: list[str] | None = None) -> None:
    """Load the configuration's agents and serve the viewer on stdin and stdout."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, required=True, help="agents configuration TOML")
    args = parser.parse_args(argv)
    with args.config.open("rb") as source:
        config = tomllib.load(source)
    with ExitStack() as cleanup:
        brains = from_config(config, cleanup)
        print(f"viewer server: agents of {args.config} ready", file=sys.stderr)
        serve(brains, sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
