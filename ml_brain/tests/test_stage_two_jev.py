"""Exercise the actual V3 planner with a deterministic local Choice transport."""

from itertools import repeat
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from ml_brain.__main__ import _build_backend
from ml_brain.backends.jev import JevBackend
from ml_brain.policies.agents import BackendError
from ml_brain.policies.space import PolicySpace
from ml_brain.tests.helpers.jev import NATION, SETTLEMENT, make_context, scripted_transport


def trade_actions():
    fields = [
        {"name": "resource", "values": ["Wood", "Grain"]},
        {"name": "side", "values": ["buy", "sell"]},
        {"name": "units", "min": 1, "max": 8},
        {"name": "price_per_unit", "min": 0, "max": 2**32 - 1},
    ]
    return {
        "order_caravan": [[{"name": "receiver_id", "values": [2, 3]}, *fields]],
        "publish_market_offers": [fields],
    }


OPENING = dict(SETTLEMENT, gold=6, inventory={"stored": {"Wood": 4}}, needs_per_turn={},
               trade={"market_offers": [], "known_markets": []}, trade_partners=[])


class StageTwoJev(unittest.TestCase):
    def backend(self, command, **kwargs):
        calls = []

        respond = scripted_transport(repeat(command), calls=calls)
        backend = JevBackend(transport=respond, space=PolicySpace(), **kwargs)
        self.addCleanup(backend.close)
        return backend, calls

    def test_two_calls_for_tax_and_storage(self):
        for kind, obs, domain, role in (
            ("set_tax_rate", NATION, {"name": "rate_bits", "min": 0, "max": 1065353216}, "nation"),
            ("set_storage_order", OPENING, {"name": "resource", "values": ["Wood", "Grain"]}, "settlement"),
        ):
            backend, calls = self.backend(kind, max_requests=2)
            action = backend.decide_candidates(obs, make_context(role, {kind: [[domain]]}))["actions"][0]
            self.assertEqual(len(calls), 2)
            options = calls[1]["questions"]["decision"]["criteria"]
            if role == "nation":
                self.assertEqual(len(options), 6)
                self.assertEqual(action["rate"], 0)
            else:
                self.assertIn("food_first", str(options))
                self.assertEqual(action["order"], ["Wood", "Grain"])

    def test_conditional_pairs_and_single_item(self):
        for kind in trade_actions():
            backend, calls = self.backend(kind, max_requests=4 if kind == "order_caravan" else 3)
            result = backend.decide_candidates(OPENING, make_context("settlement", trade_actions()))
            self.assertEqual(result["actions"][0]["offers"], [
                dict(resource="Wood", side="buy", units=1, price_per_unit=1)
            ])
            labels = [v for call in calls for v in call["questions"]["decision"]["criteria"].values()]
            self.assertNotIn('"add"', labels)
            self.assertNotIn('"done"', labels)
            if kind == "order_caravan":
                self.assertIn("to 2: Wood", labels)
                self.assertEqual(result["actions"][0]["receiver_id"], 2)
            else:
                self.assertIn("sell Wood", labels)
                self.assertNotIn("sell Grain", labels)
            self.assertIn("buy 6 units @ max 1 gold/unit", labels)
            self.assertNotIn("buy 6 units @ max 2 gold/unit", labels)

    def test_disjoint_site_shortlists_do_not_share_a_question(self):
        backend, calls = self.backend("construct")
        obs = dict(OPENING, buildings=[], territory=[
            {"position": {"x": i, "y": 2}, "buildable": True, "occupancy": {"state": "empty"}}
            for i in range(16)
        ], building_types=[{"building_type": name} for name in ("farm", "mill")])
        ctx = make_context("settlement", {})
        ctx.candidates["construct"] = [
            {"building_type": "farm", "sites": list(range(8))},
            {"building_type": "mill", "sites": list(range(8, 16))},
        ]
        backend.decide_candidates(obs, ctx)
        self.assertEqual(len(calls), 3)
        self.assertNotIn("sites", json.loads(calls[1]["state"]))
        self.assertEqual(len(calls[2]["questions"]["decision"]["criteria"]), 8)

    def test_sequential_concurrency_deadline_and_request_limit(self):
        backend, calls = self.backend("publish_market_offers", strategy="sequential")
        def run(actor):
            from dataclasses import replace
            context = replace(make_context("settlement", trade_actions()), entity_id=actor)
            return backend.decide_candidates(dict(OPENING, settlement_id=actor), context)

        with ThreadPoolExecutor(2) as pool:
            left, right = pool.map(run, [1, 2])
        self.assertEqual(left, right)
        self.assertEqual(len(calls), 10)
        self.assertEqual({json.loads(c["state"])["actor_id"] for c in calls}, {1, 2})
        limited, sent = self.backend("order_caravan", max_requests=1)
        with self.assertRaises(BackendError):
            limited.decide_candidates(OPENING, make_context("settlement", trade_actions()))
        with self.assertRaises(TimeoutError):
            limited.decide_candidates(OPENING, make_context("settlement", trade_actions(), timeout=-1))
        self.assertEqual(len(sent), 1)

    @patch.dict(os.environ, {"TYPESAFE_API_KEY": "offline-test"})
    def test_cli_identity_and_control(self):
        spec = dict(kind="jev", space=dict(version="discrete-v1", top_k="all"))
        backend = _build_backend(spec)
        self.addCleanup(backend.close)
        settings = backend.identity().settings["space"]
        self.assertEqual(settings["version"], "discrete-v1")
        self.assertIsNone(settings["top_k"])
        with self.assertRaises(ValueError):
            _build_backend(dict(spec, bins=9))
        with self.assertRaises(ValueError):
            _build_backend(dict(kind="jev", space=dict(version="unknown")))
