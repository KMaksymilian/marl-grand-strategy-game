"""Mixed online controllers against real joint turns."""

import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from ml_brain.connection.environment import DualRoleEnvironment
from ml_brain.training.episode import Controller, DemoAgent, Mode, run_episode


ROOT = Path(__file__).resolve().parents[2]
BRIDGE = Path(os.environ.get(
    "SIMULATION_BRIDGE",
    Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target")) / "debug" /
    ("simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"),
))


class Passive:
    def decide(self, observation, context):
        return {"kind": "abstain"}


@unittest.skipUnless(BRIDGE.is_file(), "Build simulation_bridge or set SIMULATION_BRIDGE.")
class OnlineRunnerTest(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(DualRoleEnvironment(
            BRIDGE, ROOT / "scenarios/ml-brains-evaluation.toml", command_limit=10,
        ))

    def test_mixed_controllers_observe_confirmed_actions_once(self):
        events = []
        train, frozen = DemoAgent(), DemoAgent()
        policies = {
            ("nation", 0): Controller(frozen, Mode.EVAL),
            ("settlement", 0): Controller(train),
            ("settlement", 1): Controller(agent=Passive()),
        }
        report = run_episode(self.env, resolve=lambda actor, _: policies[actor],
                             policy_seed=19, max_turns=2, emit=events.append,
                             retain_trajectories=False)
        self.assertFalse(report.trajectories)
        self.assertEqual(len(report.metrics), 6)
        self.assertEqual(frozen.processed, 0)
        self.assertGreater(train.processed, 0)
        rows = [e for e in events if e["event"] == "actor_turn"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len(events), 8)
        self.assertEqual(train.processed, sum(e["voluntary"] for e in rows
                                              if (e["role"], e["actor_id"]) == ("settlement", 0)))
        for row in rows:
            self.assertEqual(row["commands"], len(row["results"]))
            self.assertFalse(row["fallbacks"])
            self.assertEqual(row["decisions"], len(row["policy_counts"]))
        for turn in (events[3], events[7]):
            self.assertGreater(turn["rust_ns"], 0)
            self.assertGreater(turn["turn_ns"], turn["rust_ns"])

    def test_control_period_changes_on_transfer(self):
        calls = []
        step = self.env.step

        def resolve(actor, period):
            calls.append((actor, period))
            return Controller(DemoAgent())

        def transfer(request):
            result = step(request)
            return replace(result, lifecycle={"owner_changes": [{"settlement_id": 0}]})

        with patch.object(self.env, "step", side_effect=transfer):
            run_episode(self.env, resolve=resolve, max_turns=2)
        self.assertEqual(calls, [(("nation", 0), 0), (("settlement", 0), 0),
                                 (("settlement", 1), 0), (("settlement", 0), 1)])

    def test_reject_ambiguous_controller_and_shared_learner(self):
        with self.assertRaises(ValueError):
            Controller(DemoAgent(), agent=Passive())
        shared = Controller(DemoAgent())
        with self.assertRaisesRegex(ValueError, "multiple actors"):
            run_episode(self.env, resolve=lambda actor, period: shared, max_turns=1)

    def test_late_arrival_starts_its_own_period(self):
        reset = self.env.reset
        calls = []

        def initial(seed):
            state = reset(seed)
            return replace(state, settlement_observations={0: state.settlement_observations[0]})

        def resolve(actor, period):
            calls.append((actor, period))
            return Controller(DemoAgent())

        with patch.object(self.env, "reset", side_effect=initial):
            report = run_episode(self.env, resolve=resolve, max_turns=2)
        self.assertEqual(calls[-1], (("settlement", 1), 0))
        self.assertEqual(len(report.metrics), 5)
        self.assertEqual(len({t.turn_id for t in report.trajectories["settlement", 1]}), 1)
