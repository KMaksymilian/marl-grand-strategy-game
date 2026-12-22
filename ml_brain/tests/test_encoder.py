"""Stage 3 contract checks for actor-local inputs, before ART generalization."""

from dataclasses import replace
import os
from pathlib import Path
import unittest

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.contracts import DecisionContext
from ml_brain.environment import DualRoleEnvironment
from ml_brain.episodes.sequential import _start, run_episode
from ml_brain.policies.candidates import CandidateStage
from ml_brain.policies.encoder import Encoder
from ml_brain.policies.numeric import ACTION_TYPES, Head, Selection
from ml_brain.policies.sequential import build_packet, initial_state


ROOT = Path(__file__).resolve().parents[2]
SUBSIDIZE = ACTION_TYPES.index("subsidize")


class EncoderTest(unittest.TestCase):
    def setUp(self):
        self.encoder = Encoder()
        self.obs = {"turn": 0, "nation_id": 7, "treasury": 5}
        self.context = DecisionContext(
            0, 7, "nation", ("subsidize",), 0, float("inf"),
            candidates={"subsidize": {"settlement_ids": [3], "gold_max": 5}},
        )
        self.start = initial_state(self.obs, self.context, 3)

    def packet(self, *indices):
        script = iter(indices)
        return build_packet(self.obs, self.context, 3, lambda _: next(script))[1]

    def test_order_multiplicity_and_partial_target(self):
        head = Head(CandidateStage("settlement_id", (3, 4)))
        a, b = Selection(head, 0), Selection(head, 1)
        histories = ((), (a,), (b,), (a, a), (a, b), (b, a), (a, b, a), (b, a, a))
        states = [replace(self.start, history=h) for h in histories]
        self.assertEqual(len(set(map(self.encoder.state, states))), len(histories))

        context = replace(self.context, candidates={"subsidize": {"settlement_ids": [3, 4], "gold_max": 5}})
        def gold_state(target_index):
            script = iter((SUBSIDIZE, target_index, 0, 0))
            return build_packet(self.obs, context, 3, lambda _: next(script))[1][2].state

        left, right = gold_state(0), gold_state(1)
        self.assertEqual(left.head, right.head)
        self.assertNotEqual(self.encoder.state(left), self.encoder.state(right))
        self.assertNotEqual(self.encoder.action(left, 0), self.encoder.action(right, 0))

    def test_same_index_different_semantics(self):
        vectors = []
        for parameter, options in (
            ("price_per_unit", (7, 8)), ("amount", (7, 8)), ("settlement_id", (7, 8)),
            ("building_type", ("hut", "farm")), ("rate_bits", (0, 2**31)),
        ):
            for value in options:
                state = replace(self.start, head=Head(CandidateStage(parameter, (value,))))
                vectors.append(self.encoder.action(state, 0))
        self.assertEqual(len(set(vectors)), len(vectors))

    def test_sparse_masks_duplicates_and_falcon_round_trip(self):
        head = Head(CandidateStage("gold", (5, 5, 2), (0, 2, 3), (5, 9, 5, 2)))
        state = replace(self.start, head=head)
        enc = self.encoder
        actions = enc.legal(state)
        self.assertEqual(len(set(actions)), 3)
        self.assertEqual(tuple(enc.resolve(state, a) for a in actions), (0, 2, 3))
        with self.assertRaises(ValueError):
            enc.action(state, 1)
        with self.assertRaises(ValueError):
            enc.action(self.start, ACTION_TYPES.index("construct"))
        model = TDFalcon(Config(enc.state_dim, enc.action_dim))
        vector = enc.state(state)
        model.learn(vector, actions[1], .9)
        chosen = model.select_action(vector, actions)
        self.assertIn(enc.resolve(state, chosen), head.valid_indices)

    def test_forced_context_stop_and_reservations(self):
        steps = self.packet(SUBSIDIZE, 2, SUBSIDIZE, 1)
        self.assertTrue(steps[1].forced)
        self.assertTrue(steps[-1].forced and steps[-1].stop)
        enc = self.encoder
        self.assertNotEqual(enc.action(self.start, 0), enc.action(self.start, SUBSIDIZE))
        self.assertEqual(enc.legal(steps[-1].state), (enc.action(steps[-1].state, 0),))
        current = steps[5].state
        for change in (
            dict(history=current.history[:-1]), dict(commands=()), dict(remaining_commands=0),
            dict(remaining_turns=None), dict(role="settlement"), dict(actor_id=8),
        ):
            self.assertNotEqual(enc.state(current), enc.state(replace(current, **change)))

    def test_visible_snapshot_only_and_no_future_choices(self):
        first = self.packet(SUBSIDIZE, 2, 0)
        second = self.packet(SUBSIDIZE, 1, 0)
        self.assertNotEqual(first[2].raw_value, second[2].raw_value)
        enc = self.encoder
        for left, right in zip(first[:3], second[:3]):
            self.assertEqual(enc.state(left.state), enc.state(right.state))
            self.assertEqual(enc.legal(left.state), enc.legal(right.state))
        self.assertNotEqual(enc.state(first[3].state), enc.state(second[3].state))
        changed = initial_state(dict(self.obs, treasury=6), self.context, 3)
        self.assertNotEqual(enc.state(self.start), enc.state(changed))

    def test_signed_values_and_invalid_vectors(self):
        enc = self.encoder
        state = replace(self.start, head=Head(CandidateStage("delta", (-1, 0, 1))))
        self.check_vector(enc.state(state), enc.state_dim)
        actions = enc.legal(state)
        self.assertLess(actions[0][-1], actions[1][-1])
        self.assertLess(actions[1][-1], actions[2][-1])
        for bad in (actions[0][:-1], (*actions[0][:-1], float("nan")), enc.action(self.start, 0)):
            with self.assertRaises(ValueError):
                enc.resolve(state, bad)
        with self.assertRaises(ValueError):
            enc.action(replace(state, head=Head(CandidateStage("delta", (2**64,)))), 0)

    def test_huge_domain_without_materialization(self):
        maximum = 2**32 - 1
        state = replace(self.start, head=Head(CandidateStage("amount", range(1, maximum + 1))))
        self.check_vector(self.encoder.state(state), self.encoder.state_dim)
        self.assertEqual(self.encoder.version, 'sequential-v1')
        with self.assertRaises(ValueError):
            self.encoder.legal(state)
        last = self.encoder.action(state, maximum - 1)
        self.check_vector(last, self.encoder.action_dim)
        self.assertNotEqual(last, self.encoder.action(state, maximum - 2))
        self.assertEqual(self.encoder.resolve(state, last), maximum - 1)

    def check_vector(self, vector, width):
        self.assertEqual(len(vector), width)
        self.assertTrue(all(0 <= v <= 1 for v in vector))

    def test_rust_actor_isolation_and_determinism(self):
        exe = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        bridge = Path(os.environ.get("SIMULATION_BRIDGE", target / "debug" / exe))
        if not bridge.is_file():
            self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        scenario = ROOT / "scenarios" / "ml-brains-evaluation.toml"
        with DualRoleEnvironment(bridge, scenario, command_limit=10) as env:
            opening = env.reset(13)
            traces = run_episode(env, seed=13, max_turns=1).trajectories
        enc = self.encoder
        nation = traces["nation", 0][0].state
        settlement = traces["settlement", 0][0].state
        self.assertNotEqual(enc.state(nation), enc.state(settlement))
        before = enc.state(_start(opening, ("settlement", 0)))
        opening.nation_observations[0]["treasury"] = 123456
        self.assertEqual(Encoder().state(_start(opening, ("settlement", 0))), before)
        for steps in traces.values():
            for step in steps:
                state = step.state
                vector = enc.state(state)
                self.check_vector(vector, enc.state_dim)
                self.assertEqual(Encoder().state(state), vector)
                for index in (state.head.valid_indices[0], state.head.valid_indices[-1]):
                    action = enc.action(state, index)
                    self.check_vector(action, enc.action_dim)
                    self.assertEqual(Encoder().action(state, index), action)
                    self.assertEqual(enc.resolve(state, action), index)
