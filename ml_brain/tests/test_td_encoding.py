import unittest
from dataclasses import replace

from ml_brain.contracts import NationDecision, SettlementDecision
from ml_brain.policies.plans import Faction, Plan
from ml_brain.policies.td_encoding import action, state


def view():
    nation = {"turn": 0, "tax_rate": 0.1, "treasury": 1, "stock": {}}
    town = {
        "population": 100, "gold": 3, "buildings": [], "projects": [],
        "workforce": {"available": 3, "requested": 0}, "inventory": {"stored": {}},
        "needs_per_turn": {"Wood": 100}, "happiness": 0, "last_turn": None,
    }
    return Faction(nation, {1: town}, (), 100, 100)


def plan(*commands):
    return Plan(NationDecision(1, ()), (SettlementDecision(1, commands),))


class EncodingTests(unittest.TestCase):
    def test_time_visibility_and_masks(self):
        v = view()
        opening = state(v)
        self.assertEqual(len(opening), 198)
        v.nation["evaluator"] = {"survived": True, "reward": 1}
        self.assertEqual(opening, state(v))
        v.nation["turn"] = 100
        self.assertEqual(state(v)[0], 0)
        self.assertNotEqual(opening, state(v))
        v.nation["turn"] = 0
        del v.settlements[1]["happiness"]
        self.assertNotEqual(opening, state(v))

    def test_candidate_permutation_and_collisions(self):
        v = view()

        def sell(good, amount):
            return plan({"type": "publish_market_offers", "offers": [{
                "resource": good, "side": "sell", "units": amount, "price_per_unit": 4,
            }]})

        choices = [plan(), sell("Wood", 1), sell("Wood", 2), sell("Stone", 2)]
        before = {p.key: action(v, p) for p in choices}
        self.assertEqual(before, {p.key: action(v, p) for p in reversed(choices)})
        self.assertEqual(len(set(before.values())), len(choices))
        self.assertTrue(all(len(a) == 203 and all(0 <= x <= 1 for x in a) for a in before.values()))
        self.assertEqual(action(v, plan())[0], 1)
        other = replace(v, settlements={999: v.settlements[1]})
        renamed = Plan(NationDecision(88, ()), (SettlementDecision(999, choices[1].settlements[0].actions),))
        self.assertEqual(action(other, renamed), action(v, choices[1]))
        self.assertEqual(state(v), state(other))

    def test_construction_target_context(self):
        v = view()
        position = {"x": 1, "y": 2}
        town = v.settlements[1]
        town["territory"] = [{"position": position, "coastal": True}]
        costs = {"Wood": 10}
        town["building_types"] = [{
            "building_type": "bakery", "construction_resources": costs, "construction_turns": 2,
        }]
        p = plan({"type": "construct", "building_type": "bakery", "position": position})
        initial = action(v, p)
        costs["Wood"] = 30
        self.assertNotEqual(initial, action(v, p))
        costs["Wood"] = 10
        town["territory"][0]["coastal"] = False
        self.assertNotEqual(initial, action(v, p))
