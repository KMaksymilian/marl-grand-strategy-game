"""Verify offline response scripting and separation of provider and estimated usage."""

from collections import Counter
from contextlib import closing
from time import monotonic
import unittest

from ml_brain import DecisionContext
from ml_brain.scripts.decision_benchmark import OfflinePlanner, _script_choice, stage_two_spaces
from ml_brain.scripts.episode_usage import estimate


class BenchmarkTest(unittest.TestCase):
    def test_control_and_restricted_tax_only_differ_in_cost(self):
        counts = {}
        obs = {"turn": 0, "nation_id": 1, "treasury": 0}
        actions = {"set_tax_rate": [
            [{"name": "rate_bits", "min": 0, "max": 1065353216}],
            [{"name": "rate_bits", "values": [2147483648]}],
        ]}
        ctx = DecisionContext(0, 1, "nation", tuple(actions), 3, monotonic() + 10, 5,
                              {"subsidize": None, "actions": actions}, 3)
        for variant in stage_two_spaces():
            with closing(OfflinePlanner(variant, 3, "tax")) as backend:
                counts[variant] = row = Counter()
                result = backend.decision(obs, ctx, row)
                self.assertEqual(len(result), 3)
                for action in result:
                    self.assertAlmostEqual(action["rate"], .2)
                self.assertEqual(row["stages"], 7)
                self.assertEqual(row["target_met"], 1)
                self.assertEqual(row["requests"], row["questions"])
                self.assertGreater(row["request_bytes"], row["context_bytes"])
        self.assertEqual(counts["I"]["requests"], 7)
        self.assertGreater(counts["A"]["requests"], 7)

    def test_trade_script_requests_one_item_then_finishes(self):
        question = {"criteria": {"a": '"add"', "d": '"done"'}}
        state = {"selected_parameters": [["type", "publish_market_offers"]]}
        self.assertEqual(_script_choice(state, question, 5, "trade"), "a")
        state["selected_parameters"].append(["resource", "Wood"])
        self.assertEqual(_script_choice(state, question, 5, "trade"), "d")

    def test_token_proxy_is_separate_from_provider_counts(self):
        row = dict(request_bytes=80, response_bytes=12, confirmed_input_tokens=900)
        proxy = estimate(row, 2, 1)
        self.assertEqual(proxy["estimated_input_tokens"], 20)
        self.assertEqual(proxy["estimated_output_tokens"], 3)
        self.assertEqual(proxy["estimated_usd"], 43 / 1e6)
        self.assertEqual(row["confirmed_input_tokens"], 900)
