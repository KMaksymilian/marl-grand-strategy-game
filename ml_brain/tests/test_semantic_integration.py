from dataclasses import replace
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Config, Mode, TDFalcon
from ml_brain.contracts import DecisionContext
from ml_brain.environment import DualRoleEnvironment
from ml_brain.policies.encoding import Encoder, Profile, observation
from ml_brain.policies.numeric import Head
from ml_brain.policies.candidates import CandidateStage
from ml_brain.policies.rl import replay_trace
from ml_brain.policies.sequential import DomainConfig, build_packet, initial_state


class SemanticIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        exe = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        bridge = Path(os.getenv("SIMULATION_BRIDGE", root / "target/debug" / exe))
        if not bridge.exists():
            raise unittest.SkipTest("build simulation_bridge")
        with DualRoleEnvironment(bridge, root / "scenarios/ml-brains-evaluation.toml", command_limit=3) as env:
            cls.turn = env.reset(7)

    def inputs(self, role):
        t = self.turn
        key, obs = next(iter(getattr(t, role + "_observations").items()))
        c = t.decision_contract
        return obs, DecisionContext(t.turn, key, role, getattr(t, role + "_action_types"),
                                    0, float("inf"), c.command_limit,
                                    getattr(c, role + "s")[key], c.version)

    def test_packets(self):
        for role, command in (("nation", "subsidize"), ("settlement", "construct")):
            obs, ctx = self.inputs(role)
            domains = DomainConfig()
            start = initial_state(obs, ctx, 4, domains=domains)
            for profile in (Profile(), Profile("detailed", 16)):
                with patch.object(observation, "features", wraps=observation.features) as base:
                    enc = Encoder(start, profile)
                    model = TDFalcon(Config(enc.state_dim, enc.action_dim), Mode.EVAL)

                    def select(s):
                        actions = enc.legal(s)
                        i = enc.select_index(model, s)
                        self.assertEqual(enc.action(s, i), model.select_action(enc.state(s), actions))
                        self.assertEqual(enc.max_q(model, s), .5)
                        if not s.history:
                            return s.head.valid_indices[s.head.stage.options.index(command)]
                        return i

                    choice, trace = build_packet(obs, ctx, 4, select, domains=domains)
                    self.assertEqual(start, trace[0].state)
                    self.assertGreater(len(trace), 1)
                    self.assertEqual(replay_trace(obs, ctx, tuple(d.action for d in trace),
                                                  domains=domains), choice)
                    for d in trace:
                        self.assertEqual(len(enc.state(d.state)), enc.state_dim)
                        self.assertIn(enc.action(d.state, d.action.index), enc.legal(d.state))
                    self.assertEqual(base.call_count, 1)
                self.assertEqual(enc.schema(), Encoder(start, profile).schema())
                self.assertNotEqual(enc.schema()["id"], Encoder(start, Profile(resolution=64)).schema()["id"])
                with self.assertRaises(ValueError):
                    enc.state(replace(start, domains=None))

    def test_identity_and_ambiguity(self):
        s = initial_state(*self.inputs("nation"), 3)
        enc = Encoder(s)
        with self.assertRaises(ValueError):
            enc.state(replace(s, role="settlement"))
        changed = replace(s, observation=json.dumps(dict(json.loads(s.observation), treasury=12345678)))
        self.assertNotEqual(enc.state(s), enc.state(changed))
        self.assertEqual(enc.state(s), Encoder(s).state(s))
        head = Head(CandidateStage("settlement_id", (999999, 999998), (2, 5), tuple(range(6))))
        s = replace(s, head=head)
        with self.assertRaises(ValueError):
            enc.action(s, 1)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            enc.resolve(s, enc.action(s, 2))
        model = TDFalcon(Config(enc.state_dim, enc.action_dim, epsilon_start=1., epsilon_end=1.))
        self.assertEqual({enc.select_index(model, s) for _ in range(32)}, {2, 5})
