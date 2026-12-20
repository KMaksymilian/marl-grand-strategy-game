"""E1 economic profile preserves actor-local V3 construction and cancellation."""

from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from ml_brain.contracts import DecisionContext, NationDecision, SettlementDecision
from ml_brain.policies import economic
from ml_brain.policies.plans import Faction, Plan
from ml_brain.scripts.eval_economy import probe, run, witness


def opening():
    # Three coordinates of the train-only witness, with the V3 opening domains.
    territory = [dict(position={"x": x, "y": y}, buildable=True,
                      elevation="lowland", moisture="normal", occupancy={"state": "free"})
                 for x, y in ((14, 18), (13, 19), (15, 17))]
    types = [dict(building_type=kind, construction_resources={"Wood": 100}, recipes=[])
             for kind in ("logging_camp", "sawmill", "plantation")]
    town = dict(turn=0, settlement_id=18, territory=territory, building_types=types,
                buildings=[], projects=[], next_project_id=1, population=100,
                inventory={"stored": {"Wood": 300}}, needs_per_turn={"Wood": 10, "Bread": 10},
                workforce={"available": 100})
    context = DecisionContext(0, 18, "settlement", ("construct",), 0, float("inf"), 5,
                              {"construct": [dict(building_type=b["building_type"], sites=[0, 1, 2],
                                                  limit_group=None) for b in types],
                               "construction_limits": {}, "actions": {}}, 3)
    nation = dict(turn=0, nation_id=4, treasury=0, settlements=[])
    nation_context = DecisionContext(0, 4, "nation", (), 0, float("inf"), 5,
                                     {"subsidize": None}, 3)
    return Faction(nation, {18: town}, (nation_context, context), 100, 100)


class TestEconomy(TestCase):
    def test_reserved_site_returns_completed_prefix(self):
        view = opening()
        ctx = view.contexts[1]
        for group, site in zip(ctx.candidates["construct"], (0, 1, 0)):
            group["sites"] = [site]
        packet = economic.economic_packet(view.settlements[18], ctx)
        self.assertEqual([a["building_type"] for a in packet], ["logging_camp"])

    def test_candidate_budget_and_funded_construction(self):
        view = opening()
        packet = economic.economic_packet(view.settlements[18], view.contexts[1])
        self.assertEqual(len(packet), 3)
        self.assertEqual({cmd["building_type"] for cmd in packet},
                         {"logging_camp", "sawmill", "plantation"})
        self.assertEqual(len({(cmd["position"]["x"], cmd["position"]["y"]) for cmd in packet}), 3)
        view.settlements[18]["inventory"]["stored"]["Wood"] = 100
        packet = economic.economic_packet(view.settlements[18], view.contexts[1])
        self.assertEqual(len(packet), 1)

    def test_guard_does_not_remove_pass_or_old_cancellation(self):
        view = opening()
        view.settlements[18]["projects"] = [{"project_id": 6}]
        def plan(*actions):
            return Plan(NationDecision(4, ()), (SettlementDecision(18, actions),))
        pass_plan = plan()
        old = plan({"type": "cancel_project", "project_id": 6})
        new = plan({"type": "construct"}, {"type": "cancel_project", "project_id": 7})
        self.assertTrue(economic.protected(view, pass_plan))
        self.assertTrue(economic.protected(view, old))
        self.assertFalse(economic.protected(view, new))
        # Bound the unit test to profile assembly; domain reconstruction has its own test above.
        with patch.object(economic, "faction_v2", return_value=(pass_plan, old, new)), \
             patch.object(economic, "economy", return_value=pass_plan):
            self.assertEqual(economic.plans(view), (pass_plan, old))

    def test_witness_opening_and_sealed_map_guard(self):
        view = opening()
        actions = witness(view.settlements[18], view.contexts[1])
        self.assertEqual([a["building_type"] for a in actions], ["logging_camp", "sawmill", "plantation"])
        self.assertEqual([a["position"] for a in actions],
                         [{"x": 14, "y": 18}, {"x": 13, "y": 19}, {"x": 15, "y": 17}])
        with self.assertRaisesRegex(ValueError, "training maps"):
            probe("missing.exe", 3017)
        with self.assertRaisesRegex(ValueError, "training maps"):
            run("missing.exe", 3017, "random", StringIO())
        with self.assertRaisesRegex(ValueError, "development opening"):
            run("missing.exe", 2118, "witness", StringIO())
