"""Exercise the reset-only runner through real joint turns with restricted legal heads."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.connection.environment import DualRoleEnvironment
from ml_brain.training.episode import Controller, _start, run_episode
from ml_brain.encoding.rl.economic_v2 import Encoder
from ml_brain.policies.sequential import DomainConfig
from ml_brain.training.td_online import TDFalconLearner
from ml_brain.tests.test_online_runner import BRIDGE, ROOT, Passive


@unittest.skipUnless(BRIDGE.is_file(), "Build simulation_bridge")
class ClosureTests(unittest.TestCase):
    def play(self, forced, limit=1, transfer=None):
        with DualRoleEnvironment(BRIDGE, ROOT / "scenarios/ml-brains-evaluation.toml",
                                 command_limit=1, economic_context=True) as env:
            domains = DomainConfig()
            sample = env.reset(7)
            agents, logs = {}, {}
            for actor in forced:
                encoder = Encoder(_start(sample, ("settlement", actor), domains))
                model = TDFalcon(Config(encoder.state_dim, encoder.action_dim, seed=3))
                logs[actor] = []
                agents[actor] = TDFalconLearner(model, encoder, emit=logs[actor].append)

            def resolve(key, period):
                if key[0] == "settlement" and key[1] in agents and not period:
                    return Controller(agents[key[1]])
                return Controller(agent=Passive())

            def restrict(state):
                c = state.decision_contract
                if c is None:
                    return state
                settlements = dict(c.settlements)
                for actor, turns in forced.items():
                    if state.turn in turns:
                        settlements[actor] = dict(settlements[actor], construct=[], actions={})
                return replace(state, decision_contract=replace(c, settlements=settlements))

            reset, step = env.reset, env.step

            def advance(request):
                result = step(request)
                if result.state.turn == transfer:
                    result = replace(result, lifecycle={"owner_changes": [{"settlement_id": 0}]})
                return replace(result, state=restrict(result.state))

            with patch.object(env, "step", advance), patch.object(env, "reset", lambda s: restrict(reset(s))):
                report = run_episode(env, max_turns=limit, domains=domains, resolve=resolve)
            self.assertFalse(report.incomplete_bootstrap)
            self.assertIsNone(report.failure)
            for agent in agents.values():
                self.assertFalse(agent.eligibility.paths)
            return report, agents, {i: [e for e in log if e["event"] == "update"] for i, log in logs.items()}

    def test_matches_longer_budget_and_accounts_rewards_once(self):
        for gap in (1, 3):
            mask = {0: range(1, gap + 1)}
            report, agents, updates = self.play(mask)
            longer, reference, other = self.play(mask, gap + 1)
            self.assertEqual((report.turns, report.closure_turns), (1, gap))
            self.assertEqual(longer.closure_turns, 0)
            self.assertEqual(agents[0].model._nodes, reference[0].model._nodes)
            self.assertEqual(agents[0].model.get_metrics(), reference[0].model.get_metrics())
            expected = sum(.99**r.turn * r.reward for r in report.metrics if r.actor == ("settlement", 0))
            self.assertAlmostEqual(updates[0][-1]["reward_raw"], expected)
            self.assertEqual(updates[0][-1]["target"], other[0][-1]["target"])

    def test_no_draw_without_entries(self):
        for mask in ({0: {0}}, {0: {0, 1}}):
            report, agents, updates = self.play(mask)
            self.assertEqual(report.closure_turns, 0)
            self.assertEqual(agents[0].model.get_metrics()["choices"], 0)
            self.assertFalse(updates[0])

    def test_multi_actor_staggered_boundaries(self):
        report, _, updates = self.play({0: {1, 2}, 1: set()})
        self.assertEqual(report.closure_turns, 2)
        self.assertEqual(updates[0][-1]["elapsed_environment_turns"], 2)
        self.assertEqual(updates[1][-1]["elapsed_environment_turns"], 0)

    def test_transfer_or_episode_end_during_closure(self):
        for transfer, steps in ((2, 1), (None, 5)):
            report, _, updates = self.play({0: range(1, 7)}, transfer=transfer)
            self.assertEqual(report.closure_turns, steps)
            self.assertTrue(updates[0][-1]["terminated"])
            self.assertEqual(updates[0][-1]["owner_changed"], transfer is not None)
