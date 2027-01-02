"""Real joint execution, actor-local credit and physical settlement ownership."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.connection.environment import DualRoleEnvironment
from ml_brain.encoding.rl.economic_v2 import Encoder
from ml_brain.encoding.rl.production import ProductionEncoder
from ml_brain.connection.orchestrator import EpisodeOrchestrator
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.policies.discretization import training_domains
from ml_brain.tests.test_online_runner import BRIDGE, ROOT, Passive
from ml_brain.training.episode import Controller, _start, run_episode
from ml_brain.training.td_online import TDFalconLearner


class ScenarioNation:
    def decide(self, observation, context):
        actions = []
        if observation["turn"] == 0:
            actions = [dict(type="recruit_units", settlement_id=0, unit="levy", units=4)]
        elif observation["turn"] == 2:
            army = observation["military"]["armies"][0]
            actions = [dict(type="declare_war", target=1),
                       dict(type="move_army", army_id=army["army_id"], province_id=1)]
        return dict(kind="actions", actions=actions) if actions else dict(kind="abstain")


class ProbeLearner(TDFalconLearner):
    def __init__(self, model, encoder, actor, period, events):
        super().__init__(model, encoder, emit=events.append, trace=True)
        self.actor = actor
        self.period = period
        self.versions = []

    def select_action(self, state):
        turn = json.loads(state.observation)["turn"]
        self.versions.append((turn, self.model._updates))
        action = "clear_market_offers" if self.actor == 0 or self.period else "stop"
        if state.commands or action not in state.head.stage.options:
            action = "stop"
        return state.head.valid_indices[state.head.stage.options.index(action)]


def play(reverse=False):
    domains = training_domains()
    logs, learners, turns = {}, {}, []
    bridge = Path(os.environ.get("SIMULATION_BRIDGE", BRIDGE))
    with DualRoleEnvironment(bridge, ROOT / "scenarios/marl-control-transfer.toml",
                             command_limit=2, economic_context=True) as env:
        opening = env.reset(42)
        encoder = ProductionEncoder(Encoder(_start(opening, ("settlement", 0), domains)))
        model = TDFalcon(Config(encoder.state_dim, encoder.action_dim, max_categories=64))

        def controller(key, period):
            role, actor = key
            if role == "nation":
                return Controller(agent=ScenarioNation() if actor == 0 else Passive())
            logs[actor, period] = []
            learner = ProbeLearner(model, encoder, actor, period, logs[actor, period])
            learners[actor, period] = learner
            return Controller(learner=learner)

        resolve = AssignmentPolicy.resolve

        def bindings(policy, state, seed):
            ordered = resolve(policy, state, seed)
            return tuple(reversed(ordered)) if reverse else ordered

        collect = EpisodeOrchestrator._collect_opening

        def collect_opening(runner, state, by_actor, deadline):
            if not reverse:
                return collect(runner, state, by_actor, deadline)
            # Reverse the actual calls and the order received by the post-step updater.
            keys = sorted(by_actor, reverse=True)
            return tuple(runner._collect(*key, by_actor[key], state, deadline) for key in keys)

        with patch.object(AssignmentPolicy, "resolve", bindings), patch.object(
                EpisodeOrchestrator, "_collect_opening", collect_opening):
            report = run_episode(env, seed=42, episode_id="capture", resolve=controller,
                                 domains=domains, emit=turns.append)
    return report, learners, logs, turns, model


@unittest.skipUnless(Path(os.environ.get("SIMULATION_BRIDGE", BRIDGE)).is_file(), "Build simulation_bridge")
class JointIsolation(unittest.TestCase):
    def test_confirmed_transfer_closes_one_actor_period(self):
        report, learners, logs, turns, model = play()
        self.assertIsNone(report.failure)
        self.assertEqual(report.reason, "terminated")
        self.assertIn((1, 1), learners)
        self.assertTrue(all(not l.eligibility.paths for l in learners.values()))
        self.assertTrue(all(l.model is model for l in learners.values()))
        for turn in range(report.turns):
            versions = {v for learner in learners.values() for t, v in learner.versions if t == turn}
            self.assertEqual(len(versions), 1)
        edges = report.trajectories["settlement", 1]
        outgoing = [x for x in edges if x.owner_changed]
        self.assertEqual(len(outgoing), 1)
        last = outgoing[0]
        self.assertEqual(last.control_period, 0)
        self.assertIsNone(last.next_state)
        new = next(x for x in edges if x.control_period == 1)
        self.assertEqual(new.turn_id, last.turn_id + 1)
        old_owner = json.loads(last.state.observation)["nation"]["nation_id"]
        new_owner = json.loads(new.state.observation)["nation"]["nation_id"]
        self.assertEqual((old_owner, new_owner), (1, 0))
        updates = {key: [event for event in events if event["event"] == "update"] for key, events in logs.items()}
        old = updates[1, 0]
        self.assertEqual(sum(event["owner_changed"] for event in old), 1)
        self.assertTrue(old[-1]["terminated"])
        self.assertEqual(old[-1]["q_next_selected"], 0)
        self.assertTrue(all(event["actor_id"] == actor and event["control_period"] == period
                            for (actor, period), events in updates.items() for event in events))
        self.assertTrue(all(trace["turn"] >= new.turn_id for event in updates[1, 1] for trace in event["traces"]))
        first = [e for e in turns if e["event"] == "actor_turn" and e["role"] == "settlement" and e["turn"] == 0]
        self.assertNotEqual(first[0]["actions"], first[1]["actions"])
        self.assertNotEqual(first[0]["reward"], first[1]["reward"])
        for row in first:
            reward_updates = [e for e in updates[row["actor_id"], 0] if e["turn"] == 0 and e["kind"] == "turn"]
            self.assertEqual(len(reward_updates), 1)
            self.assertEqual(reward_updates[0]["reward_raw"], row["reward"])
        self.assertEqual(sum(e["fallbacks"] for e in turns if e["event"] == "actor_turn"), 0)

    def test_reverse_enumeration(self):
        def signature(reverse):
            report, _, _, events, model = play(reverse)
            self.assertIsNone(report.failure)
            return ([(e["actor_id"], e["turn"], e["role"], e["actions"], e["results"])
                     for e in events if e["event"] == "actor_turn"], model._nodes, model.get_metrics())
        self.assertEqual(signature(False), signature(True))
