"""Exercise the shared-opening turn through the real Rust JSONL bridge."""

import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"
SEED = 2026


class ControlledAgent:
    def __init__(self, choice):
        """Store a scripted choice and prepare to capture decision calls and outcomes."""
        self.choice = choice
        self.calls = []
        self.outcomes = []

    def decide(self, observation, context):
        """Record the opening observation and context before returning the scripted choice."""
        self.calls.append((observation, context))
        return self.choice

    def on_outcome(self, result):
        """Record the outcome routed to this fixture agent."""
        self.outcomes.append(result)


def choose(action):
    """Wrap one action in the decision format expected from agents."""
    return {"kind": "actions", "actions": [action]}


class SharedOpeningIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Locate the real bridge and capture the seeded opening used by both scenarios."""
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = (target / "debug" / executable).resolve()
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

        with DualRoleEnvironment(cls.bridge, SCENARIO) as environment:
            cls.initial = environment.reset(seed=SEED)

    def test_subsidy_is_available_to_the_caravan_chosen_at_zero_gold(self):
        """Verify that the subsidy funds a caravan chosen when its settlement still has zero gold."""
        self.run_scenario(subsidy=True)

    def test_without_subsidy_the_same_caravan_is_rejected(self):
        """Verify that the same caravan is rejected when the ruler abstains."""
        self.run_scenario(subsidy=False)

    def run_scenario(self, *, subsidy):
        """Run the seeded one-turn scenario and verify the shared views, request and outcomes."""
        self.assertEqual(len(self.initial.nation_observations), 1)
        self.assertEqual(len(self.initial.settlement_observations), 2)
        (nation_id,) = self.initial.nation_observations
        a_id, b_id = sorted(self.initial.settlement_observations)
        self.assertEqual(self.initial.nation_observations[nation_id]["capital"], a_id)

        nation_action = {"type": "subsidize", "settlement_id": a_id, "gold": 3, "resources": {}}
        a_action = {
            "type": "order_caravan",
            "receiver_id": b_id,
            "offers": [{"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}],
        }
        b_action = {"type": "clear_market_offers"}
        ruler = ControlledAgent(choose(nation_action) if subsidy else {"kind": "abstain"})
        caravan = ControlledAgent(choose(a_action))
        market = ControlledAgent(choose(b_action))
        assignments = AssignmentPolicy(
            nation={nation_id: "ruler"},
            settlement={a_id: "caravan", b_id: "market"},
        )
        with DualRoleEnvironment(self.bridge, SCENARIO) as environment:
            orchestrator = EpisodeOrchestrator(
                environment, assignments, nation_agents={"ruler": ruler},
                settlement_agents={"caravan": caravan, "market": market},
            )
            with patch.object(environment, "_exchange", wraps=environment._exchange) as exchange:
                summary = orchestrator.run_episode(seed=SEED)
            reset_bytes, step_bytes = [call.args[0] for call in exchange.call_args_list]

        self.assertTrue(summary.completed)
        self.assertIsNone(summary.failure)
        self.assertEqual(summary.final_state.turn, 1)
        (turn,) = summary.turns
        self.assertEqual(turn.intent.opening, self.initial)
        self.assertEqual([binding.agent_key for binding in turn.intent.bindings], [
            "ruler", "caravan", "market",
        ])
        self.assertEqual([choice.status for choice in turn.intent.choices], [
            "submitted" if subsidy else "abstain", "submitted", "submitted",
        ])

        views = (
            (ruler, "nation", nation_id, self.initial.nation_observations[nation_id]),
            (caravan, "settlement", a_id, self.initial.settlement_observations[a_id]),
            (market, "settlement", b_id, self.initial.settlement_observations[b_id]),
        )
        for agent, role, entity_id, expected in views:
            ((observation, context),) = agent.calls
            self.assertEqual(observation, expected)
            self.assertEqual(observation["turn"], 0)
            self.assertEqual((context.role, context.entity_id, context.turn), (role, entity_id, 0))
        self.assertEqual(ruler.calls[0][0]["treasury"], 3)
        self.assertEqual(caravan.calls[0][0]["gold"], 0)
        self.assertEqual(caravan.calls[0][0]["nation"]["nation_id"], nation_id)
        self.assertEqual(market.calls[0][0]["nation"]["nation_id"], nation_id)

        self.assertEqual(json.loads(reset_bytes), {"op": "reset", "seed": SEED})
        self.assertEqual(step_bytes, turn.intent.request_bytes)
        self.assertEqual(json.loads(step_bytes), {
            "op": "step",
            "request": {
                "turn": 0,
                "nation_decisions": (
                    [{"nation_id": nation_id, "actions": [nation_action]}] if subsidy else []
                ),
                "settlement_decisions": [
                    {"settlement_id": a_id, "actions": [a_action]},
                    {"settlement_id": b_id, "actions": [b_action]},
                ],
            },
        })

        result = turn.result
        self.assertIsNotNone(result)
        if subsidy:
            (nation_decision,) = result.nation_decisions
            self.assertEqual(ruler.outcomes, [nation_decision])
            (delivered,) = nation_decision.results
            self.assertEqual(nation_decision.nation_id, nation_id)
            self.assertEqual((delivered["index"], delivered["kind"]), (0, "subsidize"))
            self.assertEqual(delivered["outcome"], {
                "status": "applied",
                "effect": {
                    "effect": "subsidy_delivered", "settlement_id": a_id, "gold": 3,
                    "delivered": {}, "returned": {},
                },
            })
        else:
            self.assertEqual(result.nation_decisions, ())
            self.assertEqual(ruler.outcomes, [])

        a_result, b_result = result.settlement_decisions
        self.assertEqual((a_result.settlement_id, b_result.settlement_id), (a_id, b_id))
        self.assertEqual(caravan.outcomes, [a_result])
        self.assertEqual(market.outcomes, [b_result])
        (caravan_result,) = a_result.results
        (market_result,) = b_result.results
        self.assertEqual((caravan_result["index"], caravan_result["kind"]), (0, "order_caravan"))
        self.assertEqual((market_result["index"], market_result["kind"]), (0, "clear_market_offers"))
        self.assertEqual(market_result["outcome"], {
            "status": "applied", "effect": {"effect": "market_offers_cleared"},
        })
        if subsidy:
            self.assertEqual(caravan_result["outcome"], {
                "status": "applied", "effect": {"effect": "caravan_ordered", "receiver_id": b_id},
            })
        else:
            self.assertEqual(caravan_result["outcome"]["status"], "rejected")
            self.assertEqual(caravan_result["outcome"]["error"]["reason"], "insufficient_gold")
