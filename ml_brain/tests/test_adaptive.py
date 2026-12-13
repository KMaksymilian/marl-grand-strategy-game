"""Exercise bounded lookahead and actor-local projections without a provider."""

import json
from unittest import TestCase
from unittest.mock import patch

from ml_brain.backends.jev import JevBackend
from ml_brain.policies.agents import BackendError
from ml_brain.policies.candidates import CandidateStage
from ml_brain.policies.observations import CatalogCache, details, economy, table
from ml_brain.tests.test_brains_jev import _context, _SETTLEMENT, _STAFFING


class PlanningTest(TestCase):
    def run_staffing(self, strategy, **kwargs):
        self.requests = []
        self.replies = []

        def respond(body, *_):
            req = json.loads(body)
            self.requests.append(req)
            answers = {}
            for key, q in req["questions"].items():
                answers[key] = {"type": "choice", "choice": next(reversed(q["criteria"]))}
            return json.dumps({"answers": answers, "usage": {"input_tokens": 2, "output_tokens": 0}}).encode()

        backend = JevBackend(transport=respond, strategy=strategy, **kwargs)
        self.addCleanup(backend.close)
        return backend.decide_candidates(_SETTLEMENT, _context("settlement", _STAFFING),
                                         on_reply=self.replies.append)

    def test_strategies_resolve_same_conditional_path(self):
        for strategy, calls, questions in (("sequential", 3, 3), ("batch", 2, 4), ("adaptive", 2, 2)):
            with self.subTest(strategy):
                action, = self.run_staffing(strategy)["actions"]
                self.assertEqual((action["building_id"], action["workers"]), (9, 2))
                self.assertEqual(len(self.requests), calls)
                reply = self.replies[-1]
                self.assertEqual(sum(call.questions for call in reply.calls), questions)
                self.assertEqual((reply.input_tokens, reply.output_tokens), (calls * 2, 0))
                self.assertNotIn("building_types", self.requests[0]["state"])
                if strategy == "batch":
                    q = self.requests[1]["questions"]
                    self.assertIn("building_id=4", q["branch_0"]["instructions"])
                    self.assertEqual(len(q["branch_0"]["criteria"]), 2)
                    self.assertEqual(len(q["branch_1"]["criteria"]), 3)
                if strategy == "adaptive":
                    self.assertEqual(reply.calls[-1].strategy, "flat")
                    self.assertEqual(reply.calls[-1].domain_size, 5)

    def test_budget_and_dispatch_accounting(self):
        with self.assertRaises(BackendError):
            self.run_staffing("adaptive", max_requests=1)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.replies[-2].input_tokens, 2)
        self.assertEqual(self.replies[-1].status, "error")
        with patch("ml_brain.backends.jev.Thread.start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.run_staffing("adaptive")
        self.assertEqual(self.replies[-1].api_calls, 0)

    def test_only_stop_never_dispatches(self):
        backend = JevBackend(transport=lambda *_: self.fail('unexpected request'))
        self.addCleanup(backend.close)
        self.assertEqual(backend.decide_candidates(_SETTLEMENT, _context("settlement", {})),
                         {"kind": "abstain"})

    def test_catalog_invalidation_and_zero_preservation(self):
        cache = CatalogCache(1)
        obs = {"building_types": [{"building_type": "hut", "cost": {"Wood": 0}}], "gold": 0}
        catalog, dynamic = cache.split(obs)
        self.assertEqual(dynamic, {"gold": 0})
        catalog.rows[0]["cost"]["Wood"] = 99
        self.assertEqual(cache.split(obs)[0].rows[0]["cost"]["Wood"], 0)
        obs["building_types"][0]["cost"]["Wood"] = 1
        self.assertNotEqual(catalog.version, cache.split(obs)[0].version)
        obs["building_types"][0]["cost"]["Wood"] = 0
        self.assertFalse(cache.lookup(obs)[2])
        self.assertEqual((cache.hits, cache.misses), (1, 3))
        rows = [{"a": 0}, {"a": 1, "b": False}]
        self.assertEqual(table(rows)["rows"], [[0, {}], [1, {"b": False}]])

    def test_trade_context_keeps_observation_age_and_only_selected_price(self):
        obs = {"inventory": {"stored": {"Wood": 0}, "capacity": 10, "stored_total": 0},
               "needs_per_turn": {"Wood": 2}, "trade": {"known_markets": [
                   {"market": 1, "observed_turn": 4, "offers": {"Wood": {"unit_price_limit": 3}, "Clay": {}}},
                   {"market": 2, "observed_turn": 7, "offers": {}},
               ]}}
        self.assertEqual(economy(obs)["stock_minus_needs"], {"Wood": -2})
        fields = details(obs, None, CandidateStage("price_per_unit", range(1, 100)),
                         [("type", "order_caravan"), ("receiver_id", 1), ("resource", "Wood")],
                         ("inventory", "trade"))
        market, = fields["trade"]["known_markets"]
        self.assertEqual(market, {"market": 1, "observed_turn": 4, "offers": {"Wood": {"unit_price_limit": 3}}})
        self.assertEqual(len(obs["trade"]["known_markets"]), 2)
