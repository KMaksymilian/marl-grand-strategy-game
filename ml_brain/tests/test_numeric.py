"""Policy projections do not change Rust candidate legality or the environment clock."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import unittest

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.candidates import CandidateStage, InvalidChoiceError
from ml_brain.encoding.language_models.codec import _ACTION_SCHEMAS
from ml_brain.encoding.rl.numeric import ACTION_TYPES, Encoder, Head, batch, discretize
from ml_brain.policies.rl import MaskedAgent, RLAgent, replay_trace


class NumericTest(unittest.TestCase):
    def setUp(self):
        self.nation = {"turn": 0, "nation_id": 7, "treasury": 5, "tax_rate": 0.1}
        self.context = DecisionContext(
            0, 7, "nation", ("subsidize",), 0, float("inf"),
            candidates={"subsidize": {"settlement_ids": [3], "gold_max": 5}},
        )
        self.settlement = {
            "turn": 0, "settlement_id": 3, "gold": 0, "population": 1,
            "inventory": {"stored": {"Bread": 0}}, "needs_per_turn": {"Wood": 4},
            "territory": [{"position": {"x": -2, "y": 3}, "buildable": True, "coastal": False}],
            "nation": {"tax_rate": 0.1},
            "building_types": [
                {"building_type": "hut", "tier": 1, "max_workers": 2, "construction_turns": 3}
            ],
        }

    def test_exact_default_and_opt_in_quantization_preserve_endpoints_and_ids(self):
        for parameter in ("amount", "gold", "units", "workers", "price_per_unit"):
            stage = CandidateStage(parameter, range(1, 2**32))
            self.assertIs(discretize(stage, None), stage)
            self.assertEqual(discretize(stage, 3).options, (1, 2**31, 2**32 - 1))
            self.assertEqual(Head(stage).valid_indices, range(2**32 - 1))
            with self.assertRaises(ValueError):
                Head(stage).mask()
        ids = CandidateStage("site", range(1000))
        self.assertIs(discretize(ids, 3), ids)
        for invalid in (True, 1, 2.5, 2**32):
            with self.assertRaises(ValueError):
                discretize(ids, invalid)
        choices = iter((1, 0, 1, 0))
        choice = RLAgent(lambda *_: next(choices), bins=3).decide(self.nation, self.context)
        self.assertEqual(choice["actions"][0]["gold"], 3)

    def test_real_fraction_grid_over_v3_including_negative_zero(self):
        context = replace(self.context, decision_contract_version=3, allowed_action_types=("set_tax_rate",),
                          candidates={"subsidize": None, "actions": {"set_tax_rate": [
                              [{"name": "rate_bits", "min": 0, "max": 1065353216}],
                              [{"name": "rate_bits", "values": [2147483648]}],
                          ]}})
        indices = iter((ACTION_TYPES.index("set_tax_rate"), 2, 0))
        choice, trace = MaskedAgent(lambda *_: next(indices), bins=5).decide_with_trace(self.nation, context)
        self.assertEqual([trace[1].head.value(i) for i in range(5)], [0, 0.25, 0.5, 0.75, 1])
        self.assertEqual(choice["actions"][0]["rate"], 0.5)
        self.assertEqual(replay_trace(self.nation, context, trace, bins=5), choice)
        with self.assertRaises(InvalidChoiceError):
            replay_trace(self.nation, context, trace)

    def test_stable_types_conditional_masks_and_replay(self):
        self.assertEqual(ACTION_TYPES[0], "stop")
        self.assertCountEqual(ACTION_TYPES[1:], [kind for schemas in _ACTION_SCHEMAS.values() for kind in schemas])
        observations = []
        script = [2, 0, 2, 2, 0, 1, 0]

        def select(encoded, head, history):
            observations.append(encoded)
            return script[len(history)]

        choice, trace = MaskedAgent(select).decide_with_trace(self.nation, self.context)
        self.assertTrue(all(o is observations[0] for o in observations))
        self.assertEqual(trace[0].head.valid_indices, (0, 2))
        self.assertEqual(trace[5].head.mask(4), (True, True, False, False))
        self.assertEqual(trace[-1].head.valid_indices, (0,))
        self.assertEqual([step.value for step in trace], ["subsidize", 3, 3, "subsidize", 3, 2, "stop"])
        self.assertEqual(replay_trace(self.nation, self.context, trace), choice)
        for bad in (trace[:-1], trace + trace[-1:], (replace(trace[0], index=1), *trace[1:])):
            with self.assertRaises(InvalidChoiceError):
                replay_trace(self.nation, self.context, bad)
        with self.assertRaises(InvalidChoiceError):
            MaskedAgent(lambda *_: 1).decide(self.nation, self.context)

    def test_batch_padding_is_distinct_from_zero_and_cache_tracks_visible_rules(self):
        encoder = Encoder()
        with ThreadPoolExecutor(2) as pool:
            a, b, nation = pool.map(encoder.encode, [self.settlement, self.settlement, self.nation])
        self.assertIs(a.matrices[-1], b.matrices[-1])
        self.settlement["building_types"][0]["tier"] = 2
        updated = encoder.encode(self.settlement)
        self.assertNotEqual(updated.catalog_version, a.catalog_version)
        self.assertNotEqual(updated.matrices[-1].rows, a.matrices[-1].rows)
        small, large = batch([nation, a])
        self.assertEqual(small.matrices[1].mask, (False, False))
        self.assertEqual(large.matrices[1].mask, (True, True))
        self.assertEqual(large.matrices[1].ids, ("Bread", "Wood"))
        self.assertEqual(large.matrices[1].rows[0], (0, 0))
        self.assertEqual(small.matrices[-1].ids, ())
        self.assertEqual(large.matrices[-1].ids, ("hut",))
        self.assertTrue(all(-1 <= v <= 1 for m in large.matrices for row in m.rows for v in row))
        self.assertEqual(batch([]), ())

    def test_two_independent_bridges_can_share_a_stateless_selector(self):
        root = Path(__file__).resolve().parents[2]
        executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        target = Path(os.environ.get("CARGO_TARGET_DIR", root / "target"))
        bridge = Path(os.environ.get("SIMULATION_BRIDGE", target / "debug" / executable))
        if not bridge.is_file():
            self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

        def select(encoded, head, history):
            if history or encoded.role == "settlement":
                return 0
            return ACTION_TYPES.index("set_tax_rate")

        agent = MaskedAgent(select, bins=5)

        def run(seed):
            with DualRoleEnvironment(
                bridge, root / "scenarios/ml-brains-smoke.toml", command_limit=4,
            ) as env:
                episode = EpisodeOrchestrator(
                    env, AssignmentPolicy(defaults={"nation": "rl", "settlement": "rl"}),
                    nation_agents={"rl": agent}, settlement_agents={"rl": agent},
                ).run_episode(seed=seed)
                self.assertTrue(episode.completed)
                (turn,) = episode.turns
                return [choice.status for choice in turn.intent.choices]

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(run, [2026, 2027]))
        self.assertEqual(results, [["submitted", "abstain", "abstain"]] * 2)
