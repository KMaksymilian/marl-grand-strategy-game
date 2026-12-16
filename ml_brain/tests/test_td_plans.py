"""Independent, offline coverage of the faction-v2 decision profile."""

from dataclasses import replace
from random import Random
import unittest

from ml_brain.contracts import DecisionContract, TurnState
from ml_brain.policies.plans import RandomAgent, faction, plans, _funded_route


def opening(bits):
    nation = {"turn": 0, "nation_id": 7, "treasury": 1,
              "settlements": [{"settlement_id": 2, "free_capacity": 1, "gold": 3}]}
    town = {"turn": 0, "settlement_id": 2, "territory": [], "building_types": [],
            "buildings": [], "projects": [], "next_project_id": 1}
    actions = {"set_tax_rate": [[{"name": "rate_bits", "values": bits}]]} if bits else {}
    contract = DecisionContract(
        3, 5, {7: {"subsidize": None, "actions": actions}, 9: {}},
        {2: {"construct": [], "construction_limits": {}}, 99: {}},
    )
    return TurnState(0, 100, False, {7: nation, 9: {"secret": 1}},
                     {2: town, 99: {"secret": 2}}, tuple(actions), (), contract)


class PlanTests(unittest.TestCase):
    def test_caravan_visibility_and_budget(self):
        partner = dict(settlement_id=2, trade_allowed=False)
        town = dict(trade_partners=[partner], gold=1, inventory={"stored": {"Bread": 1}})
        offer = dict(side="sell", resource="Bread", units=1, price_per_unit=2)
        command = dict(receiver_id=2, offers=[offer])
        self.assertFalse(_funded_route(town, command))
        partner["trade_allowed"] = True
        self.assertTrue(_funded_route(town, command))
        offer["units"] = 2
        self.assertFalse(_funded_route(town, command))
        offer["side"] = "buy"
        self.assertFalse(_funded_route(town, command))

    def test_tiny_exhaustive_tax_domain(self):
        # Only one tax change can apply per packet. The town can only pass.
        for bits, expected in [
            ([], [None]),
            ([0, 1048576000], [None, 0, 0.25]),
            ([0, 1048576000, 1056964608], [None, 0, 0.25]),
        ]:
            options = plans(faction(opening(bits), 7, 42))
            rates = [p.nation.actions[0]["rate"] if p.nation.actions else None for p in options]
            self.assertEqual(rates, expected)
            self.assertTrue(all(not p.settlements[0].actions for p in options))
            self.assertEqual(len(options), len({p.key for p in options}))

    def test_visibility_and_ownership(self):
        state = opening([])
        view = faction(state, 7, 42)
        self.assertEqual(list(view.settlements), [2])
        self.assertEqual([(c.role, c.entity_id) for c in view.contexts],
                         [("nation", 7), ("settlement", 2)])
        state.nation_observations[7]["settlements"] = []
        self.assertEqual(plans(faction(state, 7, 42))[0].settlements, ())
        with self.assertRaises(ValueError):
            faction(replace(state, decision_contract=None), 7, 42)

    def test_uniform_over_unique_including_pass(self):
        options = plans(faction(opening([0, 1048576000]), 7, 42))
        agent, expected = RandomAgent(17), Random(17)
        with self.assertRaises(ValueError):
            agent.choose(())
        for _ in range(100):
            self.assertEqual(agent.choose(options + options[:1]), expected.choice(options))
