"""Conditional projections retain exact packet values in traces and bootstrap."""

from pathlib import Path
from unittest import TestCase
import os

from ml_brain.connection.contracts import DecisionContext
from ml_brain.connection.environment import DualRoleEnvironment
from ml_brain.training.episode import Mode, run_episode
from ml_brain.policies.candidates import CandidateStage, InvalidChoiceError
from ml_brain.encoding.rl.numeric import ACTION_TYPES, discretize
from ml_brain.policies.rl import replay_trace
from ml_brain.policies.sequential import DomainConfig, build_packet, initial_state
from ml_brain.policies.space import PolicySpace


class SemanticDomains(TestCase):
    def test_bounded_ranks(self):
        for strategy in ("log", "uniform", "context"):
            for options in ((), (3,), (3, 5, 11), (0, 3, 6, 8, 11, 12, 14, 19, 55), range(2**32)):
                stage = CandidateStage("price_per_unit", options)
                for bins in (8, 16, 32, 64):
                    kwargs = dict(strategy=strategy, anchors=(3, 3, -1, 55))
                    grid = discretize(stage, bins, **kwargs)
                    self.assertEqual(grid, discretize(stage, bins, **kwargs))
                    self.assertEqual(len(set(grid.options)), min(bins, len(options)))
                    self.assertTrue(all(x in options for x in grid.options))
                    if options:
                        self.assertEqual((options[0], options[-1]), (grid.options[0], grid.options[-1]))
                    if strategy == "context" and 3 in options:
                        self.assertIn(3, grid.options)

    def test_policy_singleton_and_exact_tax(self):
        obs = dict(turn=1, nation_id=4, treasury=20)
        context = DecisionContext(1, 4, "nation", ("set_tax_rate",), 0, float("inf"), 1,
                                  {"subsidize": None, "actions": {"set_tax_rate": [
                                      [{"name": "rate_bits", "values": [0, 0x3f800000]}]
                                  ]}}, 3)
        domains = DomainConfig(space=PolicySpace())
        choice, trace = build_packet(obs, context, 2, lambda _: ACTION_TYPES.index("set_tax_rate"),
                                     domains=domains)
        self.assertEqual(initial_state(obs, context, 2, domains=domains), trace[0].state)
        tax = trace[-1]
        self.assertTrue(tax.forced)
        self.assertFalse(tax.environment_forced)
        self.assertEqual((tax.state.raw_count, tax.state.policy_count, tax.raw_value), (2, 1, 0))
        selections = tuple(d.action for d in trace)
        self.assertEqual(choice, replay_trace(obs, context, selections, domains=domains))
        with self.assertRaises(InvalidChoiceError):
            replay_trace(obs, context, selections)

    def test_reservations_and_replay(self):
        obs = dict(turn=1, nation_id=4, treasury=100)
        context = DecisionContext(1, 4, "nation", ("subsidize",), 0, float("inf"), 2,
                                  {"subsidize": {"settlement_ids": [7], "gold_max": 100}})
        domains = DomainConfig(8)
        def select(state):
            if state.head.stage.parameter == "type":
                return ACTION_TYPES.index("subsidize")
            return state.head.stage.options.index(state.available_gold // 2)
        choice, steps = build_packet(obs, context, None, select, domains=domains)
        self.assertEqual([x.raw_value for x in steps if x.state.head.stage.parameter == "gold"], [50, 25])
        self.assertEqual(choice, replay_trace(obs, context, tuple(x.action for x in steps), domains=domains))

    def test_bootstrap(self):
        root = Path(__file__).resolve().parents[2]
        exe = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        bridge = Path(os.getenv("SIMULATION_BRIDGE", root / "target/debug" / exe))
        if not bridge.exists():
            self.skipTest("build simulation_bridge")
        domains = DomainConfig(8, space=PolicySpace())
        with DualRoleEnvironment(bridge, root / "scenarios/ml-brains-evaluation.toml", command_limit=3) as env:
            for mode in Mode:
                report = run_episode(env, seed=13, max_turns=2, domains=domains, mode=mode)
                self.assertEqual(report.reason, "truncated", report.failure)
                self.assertFalse(any(m.fallbacks for m in report.metrics))
                for trajectory in report.trajectories.values():
                    for step in trajectory:
                        self.assertEqual(step.state.domains, domains)
                        self.assertEqual(step.next_state.domains, domains)
