"""Long-lived model identity, exploration and daemon lifecycle."""
from concurrent.futures import Future
from threading import Event
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, Mode
from ml_brain.training.model_registry import ModelRegistry
from ml_brain.training.episode import _PacketAgent, UnsafeDecisionError
from ml_brain.connection.orchestrator import EpisodeOrchestrator
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.training.td_online import TDFalconLearner


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = r = ModelRegistry()
        self.actor = ("settlement", 1)
        for key in ("b", "a"):
            r.create_new_model(key, "settlement", "v1", Config(1, 1, epsilon_steps=5))

    def test_exclusive_assignment_and_compatibility(self):
        r = self.registry
        self.assertEqual(r.keys(), ["a", "b"])
        with self.assertRaises(ValueError):
            r.register("c", "settlement", "v1", r.model("b"))
        for actor, schema in [(("nation", 1), "v1"), (self.actor, "v2")]:
            with self.assertRaises(ValueError):
                r.bind_actor("a", actor, schema)
        r.bind_actor("a", self.actor, "v1")
        with self.assertRaises(ValueError):
            r.bind_actor("b", self.actor, "v1")
        with self.assertRaises(ValueError):
            r.bind_actor("a", ("settlement", 2), "v1")
        with self.assertRaises(ValueError):
            r.snapshot_model("a")
        with self.assertRaises(ValueError):
            r.reset_episode()
        r.release_actor(self.actor)
        r.bind_actor("b", self.actor, "v1")

    def test_reassignment_and_frozen_copy(self):
        r = self.registry
        model = r.bind_actor("a", self.actor, "v1")
        model.learn([0], [1], .75)
        model.select_index([0], [[0], [1]])
        rng = model._rng.getstate()
        epsilon = model.epsilon
        self.assertLess(epsilon, model.config.epsilon_start)
        r.release_actor(self.actor)
        r.reset_episode()
        frozen = r.snapshot_model("a")
        self.assertEqual(frozen.mode, Mode.EVAL)
        frozen.select_index([0], [[0], [1]])
        self.assertEqual(frozen._rng.getstate(), rng)
        self.assertEqual(frozen.get_metrics()["choices"], 1)
        self.assertEqual(r.model("b").get_metrics()["categories"], 0)
        rebound = r.bind_actor("a", ("settlement", 7), "v1")
        learner = TDFalconLearner(rebound, Config(1, 1))
        learner.reset_episode("2", 999, Mode.TRAIN)
        self.assertEqual(rebound.epsilon, epsilon)
        self.assertEqual(rebound._rng.getstate(), rng)
        self.assertGreater(rebound.predict_q([0], [1]), .5)

    def test_late_daemon_cannot_hand_off_model(self):
        r = self.registry
        model = r.bind_actor("a", self.actor, "v1")
        entered, release = Event(), Event()

        class SlowEncoder:
            state_dim = action_dim = 1

            def select_index(self, model, state):
                entered.set()
                if not release.wait(5):
                    raise AssertionError("worker never released")
                return model.select_index([0], [[0], [1]])

        packet = _PacketAgent(TDFalconLearner(model, SlowEncoder()), 1)
        runner = EpisodeOrchestrator(None, AssignmentPolicy(), nation_agents={}, settlement_agents={})

        def expire(timeout):
            self.assertTrue(entered.wait(2))
            clock.return_value = 10
            raise TimeoutError

        with patch("ml_brain.connection.orchestrator.monotonic", return_value=0) as clock, \
                patch.object(Future, "result", side_effect=expire), \
                patch.object(packet, "_choose", side_effect=lambda *_: packet.learner.select_action(None)):
            try:
                with self.assertRaises(TimeoutError):
                    runner._call_until("actor", lambda: packet.decide(None, None), 10)
                with self.assertRaises(UnsafeDecisionError):
                    packet.lease.close(grace=0)
                with self.assertRaises(UnsafeDecisionError):
                    r.release_actor(self.actor)
                with self.assertRaises(ValueError):
                    r.bind_actor("a", ("settlement", 2), "v1")
            finally:
                release.set()
                packet.lease.close()
        with self.assertRaises(TimeoutError):
            packet.decide(None, None)
        self.assertEqual(model.get_metrics()["choices"], 1)
        r.release_actor(self.actor)
