"""The direct projection must preserve all original float channels and option order."""
import os
from pathlib import Path
import unittest

from ml_brain.connection.contracts import DecisionContext
from ml_brain.encoding.rl.frozen_production import vectors
from ml_brain.encoding.rl.production import encoder_for
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.sequential import build_packet
from ml_brain.training import batch
from ml_brain.tests.test_online_runner import BRIDGE


@unittest.skipUnless(Path(os.environ.get("SIMULATION_BRIDGE", BRIDGE)).is_file(), "Build simulation_bridge")
class FrozenProjectionTest(unittest.TestCase):
    def test_exact_vectors(self):
        plan = batch.Plan()
        with batch.environment(plan) as env:
            opening = env.reset(42)
            contract = opening.decision_contract
            obs = opening.settlement_observations[0]
            ctx = DecisionContext(opening.turn, 0, "settlement", opening.settlement_action_types,
                                  0, float("inf"), 3, contract.settlements[0], contract.version)
            encoder = encoder_for(plan, opening, compact=True)
            for command in ("construct", "set_building_workers", "set_storage_order",
                            "set_building_recipe", "order_caravan", "publish_market_offers"):
                def choose(state):
                    head = state.head
                    if head.stage.parameter == "type":
                        option = "stop" if state.commands else command
                        return head.valid_indices[head.stage.options.index(option)]
                    if head.stage.parameter == "more":
                        return head.valid_indices[head.stage.options.index("done")]
                    return head.valid_indices[0]
                _, decisions = build_packet(obs, ctx, 100, choose, domains=training_domains(16),
                                            forecast=env.forecast)
                for decision in decisions:
                    with self.subTest(command=command, head=decision.state.head.stage.parameter):
                        self.assertEqual(vectors(decision.state), (encoder.state(decision.state),
                                                                 encoder.legal(decision.state)))
