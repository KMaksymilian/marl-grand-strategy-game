"""Semantic invariants of the dynamic packet channels."""

from dataclasses import replace
import unittest

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.candidates import CandidateStage
from ml_brain.encoding.dynamic import action, features
from ml_brain.encoding.rl.numeric import Head, Selection, ACTION_TYPES
from ml_brain.policies.sequential import initial_state, build_packet


class DynamicTest(unittest.TestCase):
    def setUp(self):
        self.obs = {"nation_id": 1, "turn": 1, "treasury": 100, "settlements": [
            {"settlement_id": i, "gold": gold, "free_capacity": 1} for i, gold in ((1, 0), (2, 60), (9, 0))
        ]}
        self.ctx = DecisionContext(1, 1, "nation", ("subsidize",), 0, float("inf"),
                                   candidates={"subsidize": {"settlement_ids": [1, 2, 9], "gold_max": 100}})
        self.state = initial_state(self.obs, self.ctx, None)

    def test_targets_budget_and_exact_prefix(self):
        def packet(target):
            script = iter((ACTION_TYPES.index("subsidize"), target, 79, 0))
            return build_packet(self.obs, self.ctx, None, lambda _: next(script))[1]
        a, b = packet(0), packet(1)
        for detailed in (False, True):
            def vector(step):
                return features(step.state, self.obs, detailed)
            self.assertEqual(vector(a[1]), vector(b[1]))
            self.assertNotEqual(vector(a[2]), vector(b[2]))
            self.assertEqual(a[3].state.available_gold, 20)
            self.assertGreater(vector(a[3])["budget.reserved_gold"], 0)
            targets = [action(a[1].state, self.obs, detailed, i) for i in range(3)]
            self.assertEqual(targets[0], targets[2])
            self.assertNotEqual(targets[0], targets[1])

    def test_order_multiplicity_force_prefix_and_quantity(self):
        head = Head(CandidateStage("gold", (30, 31, 90)))
        a, b, c = [Selection(head, i) for i in range(3)]
        forced = Selection(Head(CandidateStage("gold", (30,))), 0)
        def vector(*history):
            return tuple(features(replace(self.state, history=history), self.obs, False).values())
        self.assertNotEqual(vector(a, b), vector(b, a))
        self.assertNotEqual(vector(a), vector(a, a))
        self.assertNotEqual(vector(a), vector(forced))
        def distance(x, y):
            return sum(abs(i - j) for i, j in zip(vector(a, x), vector(a, y)))
        self.assertLess(distance(a, b), distance(a, c))

    def test_units_categories_and_sparse_slots(self):
        def candidate(key, value):
            head = Head(CandidateStage(key, (value,), (1,), (value, value)))
            state = replace(self.state, head=head)
            with self.assertRaises(ValueError):
                action(state, {}, False, 0)
            return tuple(action(state, {}, False, 1).values())
        cases = (("price_per_unit", 3), ("units", 3), ("rate_bits", 0x3f800000),
                 ("building_type", "plantation"), ("building_type", "bakery"),
                 ("resource", "IronOre"), ("resource", "TinOre"), ("side", "buy"), ("side", "sell"))
        vectors = {candidate(*case) for case in cases}
        self.assertEqual(len(vectors), len(cases))
        self.assertTrue(all(0 <= v <= 1 for row in vectors for v in row))

    def test_storage_strategies(self):
        from ml_brain.policies.profiles import STORAGE_DESCRIPTIONS
        head = Head(CandidateStage("storage_strategy", tuple(STORAGE_DESCRIPTIONS)))
        state = replace(self.state, head=head)
        vectors = {tuple(action(state, {}, False, i).values()) for i in head.valid_indices}
        self.assertEqual(len(vectors), len(STORAGE_DESCRIPTIONS))
