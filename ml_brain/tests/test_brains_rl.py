"""Verify numeric policy decisions and submission through the Rust bridge."""

import os
from pathlib import Path
from threading import Event
import unittest

from ml_brain import (
    AssignmentPolicy,
    DecisionContext,
    DualRoleEnvironment,
    EpisodeOrchestrator,
    NumericActionSpace,
    RLAgent,
)
from ml_brain.encoding.language_models.codec import InvalidChoiceError
from ml_brain.tests.test_brains_orchestrator import StubEnvironment


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"
NATION_CONTEXT = DecisionContext(0, 0, "nation", ("set_tax_rate",), 17, 100.0)
TAX_LOW = {"kind": "actions", "actions": [{"type": "set_tax_rate", "rate": 0.1}]}
TAX_HIGH = {"kind": "actions", "actions": [{"type": "set_tax_rate", "rate": 0.2}]}
ABSTAIN = {"kind": "abstain"}


class NumericActionSpaceTest(unittest.TestCase):
    def setUp(self):
        """Build a numeric action space with unsorted, repeated tax candidates."""
        self.space = NumericActionSpace(
            {}, NATION_CONTEXT, candidates=lambda *_: (TAX_HIGH, TAX_LOW, TAX_HIGH),
        )

    def test_choice_indices_are_canonical_and_isolated_from_mutation(self):
        """Verify that canonical action indices and stored choices are unaffected by caller mutations."""
        choices = self.space.choices
        self.assertEqual(choices, (ABSTAIN, TAX_LOW, TAX_HIGH))
        choices[1]["actions"][0]["rate"] = 0.9
        self.assertEqual(self.space.decode(0), ABSTAIN)
        self.assertEqual(self.space.decode(1), TAX_LOW)
        result = self.space.decode(2)
        result["actions"].clear()
        self.assertEqual(self.space.decode(2), TAX_HIGH)

    def test_score_vectors_follow_the_same_order_with_first_index_winning_ties(self):
        """Verify that score vectors use canonical choice order, precise comparisons and the first index for ties."""
        self.assertEqual(self.space.decode(iter((0.2, 0.3, 0.3))), TAX_LOW)
        self.assertEqual(self.space.decode((0.2, 0.3, 0.4)), TAX_HIGH)
        self.assertEqual(self.space.decode([0, 2**53, 2**53 + 1]), TAX_HIGH)
        self.assertEqual(self.space.decode((0, 0, 0)), ABSTAIN)

    def test_rejects_bad_indices_and_scores(self):
        """Verify that out-of-range indices and malformed or nonfinite score vectors are rejected."""
        for value in (True, -1, 3, 1.0, "2", [0, 1], [0, 1, 2, 3],
                      [float("nan"), 1, 2], [0, float("inf"), 2], [0, "1", 2],
                      {0, 1, 2}, frozenset((0, 1, 2))):
            with self.subTest(value=value), self.assertRaises(InvalidChoiceError):
                self.space.decode(value)

    def test_rejects_candidates_whose_action_is_unavailable_for_the_role(self):
        """Verify that an action unavailable to the role cannot enter its candidate space."""
        choice = {"kind": "actions", "actions": [{"type": "clear_market_offers"}]}
        with self.assertRaises(InvalidChoiceError):
            NumericActionSpace({}, NATION_CONTEXT, candidates=lambda *_: (choice,))

    def test_defaults_offer_concrete_staffing_and_recipe_alternatives(self):
        """Verify that default candidates offer staffing and recipe changes while omitting the current staffing level."""
        context = DecisionContext(
            0, 4, "settlement", ("set_building_workers", "set_building_recipe"), 17, 100.0,
        )
        observation = {
            "workforce": {"available": 8, "requested": 5},
            "buildings": [{
                "building_id": 12, "building_type": "Mill", "active": True,
                "max_workers": 10, "requested_workers": 3, "selected_recipe_id": "flour",
            }],
            "building_types": [{
                "building_type": "Mill", "recipes": [{"id": "flour"}, {"id": "bran"}],
            }],
        }
        space = NumericActionSpace(observation, context)
        actions = [choice["actions"][0] for choice in space.choices[1:]]
        self.assertIn({"type": "set_building_workers", "building_id": 12, "workers": 0}, actions)
        self.assertIn({"type": "set_building_recipe", "building_id": 12, "recipe_id": "bran"}, actions)
        self.assertNotIn({"type": "set_building_workers", "building_id": 12, "workers": 3}, actions)


class RLOrchestratorTest(unittest.TestCase):
    def test_timed_out_selector_cannot_overlap_across_agent_wrappers(self):
        """Verify that wrappers sharing a timed-out selector cannot run overlapping calls."""
        release = Event()
        started = Event()
        completed = Event()
        overlapping_call = Event()
        self.addCleanup(release.set)

        def shared_select(observation, context, choices):
            """Keep the nation call blocked and record whether a settlement call overlaps it."""
            if context.role == "settlement":
                overlapping_call.set()
                return 0
            started.set()
            release.wait()
            completed.set()
            return 0

        assignments = AssignmentPolicy(
            defaults={"nation": "shared", "settlement": "independent"},
            settlement={0: "shared"},
        )
        summary = EpisodeOrchestrator(
            StubEnvironment(), assignments,
            nation_agents={"shared": RLAgent(shared_select)},
            settlement_agents={
                "shared": RLAgent(shared_select),
                "independent": RLAgent(lambda *_: 0),
            },
            actor_timeout_s=0.2, turn_decision_timeout_s=2,
        ).run_episode()

        self.assertTrue(started.is_set())
        self.assertFalse(completed.is_set())
        self.assertFalse(overlapping_call.is_set())
        (turn,) = summary.turns
        self.assertEqual(
            [choice.status for choice in turn.intent.choices],
            ["timeout", "timeout", "abstain"],
        )
        release.set()
        self.assertTrue(completed.wait(1))


class RLBridgeSmokeTest(unittest.TestCase):
    def test_numeric_agents_submit_commands_for_both_roles(self):
        """Verify that numeric choices submit actions for both roles and an invalid index submits none."""
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            bridge = target / "debug" / executable
            if not bridge.is_file():
                self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

        clear_offers = {"kind": "actions", "actions": [{"type": "clear_market_offers"}]}

        def select_nation(observation, context, choices):
            """Select the high tax rate by its index in the nation action space."""
            return choices.index(TAX_HIGH)

        def select_settlement(observation, context, choices):
            """Score the first settlement's market action and return an invalid index for the other settlement."""
            return [0, 1] if context.entity_id == 0 else len(choices)

        assignments = AssignmentPolicy(defaults={"nation": "numeric", "settlement": "numeric"})
        with DualRoleEnvironment(bridge, SCENARIO) as environment:
            summary = EpisodeOrchestrator(
                environment, assignments, policy_seed=17,
                nation_agents={"numeric": RLAgent(select_nation)},
                settlement_agents={
                    "numeric": RLAgent(select_settlement, candidates=lambda *_: (clear_offers,)),
                },
            ).run_episode(seed=2026)

        self.assertTrue(summary.completed)
        (turn,) = summary.turns
        nation, settlement, invalid = turn.intent.choices
        self.assertEqual(
            [nation.status, settlement.status, invalid.status],
            ["submitted", "submitted", "invalid_output"],
        )
        self.assertEqual(nation.actions, tuple(TAX_HIGH["actions"]))
        self.assertEqual(settlement.actions, tuple(clear_offers["actions"]))
        self.assertEqual(invalid.actions, ())
        self.assertIsNotNone(turn.result)
        (nation_result,) = turn.result.nation_decisions
        (settlement_result,) = turn.result.settlement_decisions
        self.assertEqual(settlement_result.settlement_id, 0)
        (tax,) = nation_result.results
        (market,) = settlement_result.results
        self.assertEqual(tax["outcome"], {
            "status": "applied", "effect": {"effect": "tax_rate_set", "rate": 0.2},
        })
        self.assertEqual(market["outcome"], {
            "status": "applied", "effect": {"effect": "market_offers_cleared"},
        })
