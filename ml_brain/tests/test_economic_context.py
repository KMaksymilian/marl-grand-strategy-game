"""Exercise the actual V3 cursor, Rust projection and the frozen model interface."""
import json
import unittest
from dataclasses import replace

from ml_brain.contracts import DecisionContext
from ml_brain.policies.sequential import build_packet
from ml_brain.scripts.batch import Plan, environment, encoder_for, training_domains
from ml_brain.tests.test_online_runner import BRIDGE


@unittest.skipUnless(BRIDGE.is_file(), "Build simulation_bridge")
class EconomicContext(unittest.TestCase):
    def setUp(self):
        self.p = Plan(profile="economic_v2", command_limit=3)
        self.env = environment(self.p)
        self.addCleanup(self.env.close)
        self.start = self.env.reset(42)
        self.obs = self.start.settlement_observations[0]
        self.encoder = encoder_for(self.p, self.start)

    def test_variant_and_plan(self):
        contract = self.start.decision_contract
        ctx = DecisionContext(0, 0, "settlement", self.start.settlement_action_types, 0,
                              float("inf"), 3, contract.settlements[0], contract.version)
        stages = []

        def choose(state):
            stages.append(state)
            self.assertTrue(all(0 <= v <= 1 for row in self.encoder.legal(state) for v in row))
            self.encoder.state(state)
            stage = state.head.stage
            if stage.parameter == "type":
                value = ("set_building_workers", "set_storage_order", "stop")[len(state.commands)]
            elif stage.parameter == "workers":
                value = 0
            else:
                value = stage.options[0]
            return state.head.valid_indices[stage.options.index(value)]

        choice, decisions = build_packet(self.obs, ctx, 3, choose, domains=training_domains(self.p.profile, 16),
                                 forecast=self.env.forecast)
        from ml_brain.policies.rl import replay_trace
        self.assertEqual(replay_trace(self.obs, ctx, tuple(d.action for d in decisions),
                                      domains=training_domains(self.p.profile, 16),
                                      forecast=self.env.forecast), choice)
        self.assertEqual(choice["actions"][0]["workers"], 0)
        opening = self.obs["economic_forecast"]
        self.assertGreater(opening["resources"]["Grain"]["feasible_output"], 0)
        workers = next(s for s in stages if s.head.stage.parameter == "workers")
        variants = json.loads(workers.projection)["variants"]
        self.assertEqual(variants[0]["feasible_output"], 0)
        storage = next(s for s in stages if s.head.stage.parameter == "resource")
        plan = json.loads(storage.projection)["economic_forecast"]
        self.assertEqual(plan["resources"]["Grain"]["feasible_output"], 0)
        self.assertEqual(self.env.forecast(0, 0, [], [])["economic_forecast"], opening)
        self.assertNotEqual(self.encoder.state(storage), self.encoder.state(replace(storage, projection=None)))

    def test_resource_deltas_survive_equal_aggregate_loss(self):
        from copy import deepcopy
        from ml_brain.policies.encoding.economic import totals

        plan = self.obs["economic_forecast"]
        alternative = deepcopy(plan)
        grain, stone = (alternative["resources"][k] for k in ("Grain", "Stone"))
        grain["expected_loss"], stone["expected_loss"] = 0, 1
        other = deepcopy(alternative)
        grain["expected_loss"], stone["expected_loss"] = 1, 0
        self.assertEqual(totals(alternative), totals(other))
        self.assertNotEqual(totals(alternative, "Grain"), totals(other, "Grain"))

    def test_schemas_and_rejection(self):
        v1 = encoder_for(replace(self.p, profile="contextual"), self.start)
        self.assertNotEqual(v1.schema()["id"], self.encoder.schema()["id"])
        self.assertEqual(self.encoder.schema()["context_version"], 2)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.env.forecast(1, 0, [], [])
        action = dict(type="set_building_workers", building_id=1, workers=0)
        result = self.env.forecast(0, 0, [action, action], [action])
        self.assertEqual(result["rejected"], [1])
        self.assertEqual(result["variants"], [None])
