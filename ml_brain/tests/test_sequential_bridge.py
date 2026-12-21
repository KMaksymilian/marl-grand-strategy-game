"""Run sequential policies against the real Rust simulation."""

import json
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_brain.environment import DualRoleEnvironment, StepOutcomeUnknown
from ml_brain.episodes.sequential import CreditAssignment, DemoAgent, Mode, run_episode


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-evaluation.toml"
SMOKE = ROOT / "scenarios" / "ml-brains-smoke.toml"


class Recorder(DemoAgent):
    def reset_episode(self, episode_id, seed, mode):
        super().reset_episode(episode_id, seed, mode)
        self.observed = []
        self.batches = []
        self.queries = []

    def max_q(self, state):
        self.queries.append((state, len(self.observed), len(self.batches)))
        return (10 if state.role == "nation" else 1) + state.actor_id

    def observe_transition(self, transition):
        self.observed.append(transition)

    def learn_trajectory(self, steps):
        self.batches.append(tuple(steps))


class InvalidAgent(Recorder):
    def select_action(self, state):
        return state.head.width


class SequentialBridgeTest(unittest.TestCase):
    def setUp(self):
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            bridge = target / "debug" / executable
            if not bridge.is_file():
                self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        self.bridge = bridge
        self.agents = []

    def factory(self, agent_type=Recorder):
        agent = agent_type()
        self.agents.append(agent)
        return agent

    def test_seed_reset_actor_isolation_and_truncation(self):
        with DualRoleEnvironment(self.bridge, SCENARIO, command_limit=10) as env:
            opening = env.reset(13)
            first = run_episode(env, seed=13, max_turns=2)
            replay = run_episode(env, seed=13, max_turns=2)
            fresh = run_episode(env, episode_id="new", seed=13, max_turns=1)
        self.assertEqual(first.trajectories, replay.trajectories)
        self.assertEqual((first.reason, first.turns), ("truncated", 2))
        self.assertEqual(len(first.metrics), 6)
        all_steps = [t for steps in first.trajectories.values() for t in steps]
        self.assertEqual(sum(m.transitions for m in first.metrics), len(all_steps))
        self.assertEqual(sum(m.forced for m in first.metrics), sum(t.forced for t in all_steps))
        self.assertEqual(sum(m.reward for m in first.metrics), sum(t.reward for t in all_steps))
        self.assertTrue(any(m.commands > 1 for m in first.metrics))
        for actor, steps in first.trajectories.items():
            for row in first.metrics:
                if row.actor != actor:
                    continue
                turn = [s for s in steps if s.turn_id == row.turn]
                self.assertEqual(len(turn[-1].results), row.commands)
                self.assertEqual(sum(s.feedback is not None for s in turn), 1)
                self.assertEqual(sum(s.reward for s in turn), row.reward)
        self.assertFalse(any(m.fallbacks for m in first.metrics))
        self.assertEqual(set(first.trajectories), {("nation", 0), ("settlement", 0), ("settlement", 1)})
        for key, steps in first.trajectories.items():
            role, actor_id = key
            views = opening.nation_observations if role == "nation" else opening.settlement_observations
            self.assertEqual(json.loads(steps[0].state.observation), views[actor_id])
            self.assertEqual(len({t.turn_id for t in steps}), 2)
            self.assertTrue(steps[-1].truncated)
            self.assertFalse(steps[-1].terminated)
            self.assertEqual(steps[-1].discount, 0.99)
            self.assertEqual(sum(t.truncated for t in steps), 1)
            for t in steps:
                for state in (t.state, t.next_state):
                    self.assertEqual((state.role, state.actor_id), key)
            for current, following in zip(steps, steps[1:]):
                self.assertEqual(current.next_state, following.state)
            reset = fresh.trajectories[key]
            self.assertEqual({t.episode_id for t in reset}, {"new"})
            self.assertEqual({t.turn_id for t in reset}, {steps[0].turn_id})

    def test_default_target_is_frozen_once_per_actor_before_callbacks(self):
        with DualRoleEnvironment(self.bridge, SCENARIO, command_limit=10) as env:
            report = run_episode(env, self.factory, max_turns=1)
        self.assertEqual(len(self.agents), 3)
        for agent in self.agents:
            first = agent.observed[0]
            raw = report.trajectories[first.role, first.actor_id]
            self.assertTrue(raw[-1].truncated)
            self.assertEqual(agent.queries, [(raw[-1].next_state, 0, 0)])
            expected_q = (10 if first.role == "nation" else 1) + first.actor_id
            target = raw[-1].reward + 0.99 * expected_q
            self.assertTrue(all(t.target is None for t in raw))
            self.assertTrue(agent.observed[-1].stop)
            self.assertEqual([(t.state, t.action) for t in agent.observed],
                             [(t.state, t.action) for t in raw if not t.forced])
            for step in agent.observed:
                self.assertAlmostEqual(step.target, target)
            self.assertEqual(agent.batches, [tuple(reversed(agent.observed))])

    def test_one_step_targets_preserve_simulation_order_and_rewards(self):
        with DualRoleEnvironment(self.bridge, SCENARIO, command_limit=10) as env:
            shared = run_episode(env, max_turns=1)
            local = run_episode(env, self.factory, max_turns=1, reverse=False,
                                credit_assignment=CreditAssignment.ONE_STEP_TD)
        self.assertEqual(shared.trajectories, local.trajectories)
        self.assertEqual(shared.metrics, local.metrics)
        for agent in self.agents:
            self.assertEqual(agent.batches, [tuple(agent.observed)])
            self.assertEqual([q[0] for q in agent.queries], [t.next_state for t in agent.observed])
            for step in agent.observed:
                q = (10 if step.role == "nation" else 1) + step.actor_id
                self.assertAlmostEqual(step.target, step.reward + step.discount * q)

    def test_training_reverses_each_actor_and_eval_does_not_update(self):
        with DualRoleEnvironment(self.bridge, SMOKE, command_limit=10) as env:
            report = run_episode(env, self.factory, mode=Mode.TRAIN, reverse=True)
            self.assertEqual(report.reason, "terminated")
            self.assertEqual(len(self.agents), 3)
            self.assertTrue(any(len(batch) > 1 for a in self.agents for batch in a.batches))
            for agent in self.agents:
                (batch,) = agent.batches
                key = batch[0].role, batch[0].actor_id
                steps = report.trajectories[key]
                self.assertTrue(steps[-1].terminated)
                self.assertEqual(agent.queries, [])
                self.assertTrue(all(t.target == steps[-1].reward for t in batch))
                self.assertEqual(steps[-1].discount, 0)
                self.assertEqual(batch, tuple(reversed(agent.observed)))
                self.assertEqual([t.decision_index for t in batch],
                                 [t.decision_index for t in reversed(steps) if not t.forced])
            self.agents.clear()
            evaluation = run_episode(env, self.factory, mode=Mode.EVAL)
            self.assertTrue(evaluation.trajectories)
            self.assertEqual(len(self.agents), 3)
            self.assert_no_updates()

    def assert_no_updates(self):
        for agent in self.agents:
            self.assertEqual(agent.observed, [])
            self.assertEqual(agent.batches, [])
            self.assertEqual(agent.queries, [])

    def test_invalid_selection_uses_fallback_without_learning(self):
        with DualRoleEnvironment(self.bridge, SMOKE, command_limit=10) as env:
            report = run_episode(env, lambda: self.factory(InvalidAgent))
        self.assertEqual(report.turns, 1)
        self.assertEqual(sum(m.fallbacks for m in report.metrics), 3)
        self.assertEqual(sum(m.stops for m in report.metrics), 0)
        self.assertEqual(len(report.trajectories), 3)
        for steps in report.trajectories.values():
            self.assertTrue(steps[-1].fallback)
        self.assert_no_updates()

    def test_elimination_and_transfer_close_only_the_outgoing_trajectories(self):
        # Inject lifecycle events absent from this peaceful fixture after real settlement.
        with DualRoleEnvironment(self.bridge, SCENARIO, command_limit=10) as env:
            step = env.step

            def change_roster(request):
                result = step(request)
                state = replace(result.state, nation_observations={})
                changes = [{"settlement_id": 0, "from_nation_id": 0, "to_nation_id": 1}]
                return replace(result, state=state,
                               lifecycle={"owner_changes": changes, "extinct_nation_ids": [0]})

            with patch.object(env, "step", side_effect=change_roster):
                report = run_episode(env, self.factory, max_turns=2)
        self.assertEqual(len(self.agents), 4)
        nation = report.trajectories["nation", 0][-1]
        self.assertTrue(nation.terminated)
        self.assertEqual(nation.discount, 0)
        self.assertIsNone(nation.next_state)
        boundaries = [t for t in report.trajectories["settlement", 0] if t.owner_changed]
        self.assertEqual(len(boundaries), 2)
        self.assertTrue(all(t.terminated and t.next_state is None for t in boundaries))
        self.assertTrue(report.trajectories["settlement", 1][-1].truncated)

    def test_unconfirmed_step_never_updates_agents(self):
        with DualRoleEnvironment(self.bridge, SMOKE, command_limit=10) as env:
            with patch.object(env, "step", side_effect=StepOutcomeUnknown("lost response")):
                report = run_episode(env, self.factory)
        self.assertEqual((report.reason, report.turns), ("step_error", 0))
        self.assertEqual(len(self.agents), 3)
        self.assert_no_updates()
