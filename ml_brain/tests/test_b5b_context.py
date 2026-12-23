"""Controlled changes to one actor's snapshot, without an evaluator or a live world."""
import json
from dataclasses import replace
import unittest

from ml_brain.algorithms.td_falcon.partition import CONTEXTS
from ml_brain.policies.candidates import CandidateStage, InvalidChoiceError
from ml_brain.policies.context import provide
from ml_brain.policies.encoding.contextual import ContextEncoder
from ml_brain.policies.encoding.dynamic import PARAMETERS
from ml_brain.policies.numeric import ACTION_TYPES, Head, Selection
from ml_brain.policies.profiles import STORAGE_DESCRIPTIONS
from ml_brain.policies.sequential import DecisionState


def cursor(obs, parameter, options, *, role="settlement", **pending):
    history = []
    for name, value in pending.items():
        head = Head(CandidateStage(name, (value,)))
        history.append(Selection(head, head.valid_indices[0]))
    return DecisionState(role, 0, json.dumps(obs), "{}", Head(CandidateStage(parameter, options)),
                         remaining_commands=2, remaining_turns=None, history=tuple(history))


def storage(**changes):
    obs = dict(inventory=dict(capacity=100, stored_total=20, stored={"Bread": 20},
                              storage_order=["Wood", "Bread"], pending={"Wood": 4}),
               needs_per_turn={"Bread": 50}, last_turn={"lost": {"Bread": 5}})
    obs.update(changes)
    return cursor(obs, "storage_strategy", tuple(STORAGE_DESCRIPTIONS), type="set_storage_order")


class ProjectionTest(unittest.TestCase):
    def test_command_and_parameter_inventory(self):
        # Exercise the projection for every known field, including optional policy heads.
        routes = {
            "construction": {"construct": "building_type site", "upgrade": "building_id building_type",
                             "demolish": "building_id", "cancel_project": "project_id"},
            "storage": {"set_storage_order": "storage_strategy resource more"},
            "workers": {"set_building_workers": "building_id workers productivity_percent"},
            "recipe": {"set_building_recipe": "building_id recipe_id"},
            "trade": {"publish_market_offers": "resource side units price_per_unit more",
                      "order_caravan": "receiver_id resource side units price_per_unit more",
                      "clear_market_offers": ""},
            "other": {"set_tax_rate": "rate_bits rate_percent", "enact_decree": "decree",
                      "revoke_decree": "decree", "subsidize": "settlement_id gold resource amount more",
                      "declare_war": "target", "declare_embargo": "target", "lift_embargo": "target",
                      "break_alliance": "target", "break_trade_agreement": "target",
                      "propose_treaty": "target treaty", "respond_to_proposal": "proposer treaty accept",
                      "recruit_units": "settlement_id unit units", "disband_army": "army_id",
                      "merge_armies": "army_id into", "split_army": "army_id unit_index more",
                      "move_army": "army_id province_id"},
        }
        self.assertEqual({"stop"} | {k for group in routes.values() for k in group}, set(ACTION_TYPES))
        self.assertEqual({"type"} | {p for group in routes.values() for fields in group.values()
                                     for p in fields.split()}, set(PARAMETERS))
        for family, commands in routes.items():
            role = "nation" if family == "other" else "settlement"
            obs = {} if role == "nation" else {"territory": [{"buildable": True}]}
            start = cursor(obs, "type", ("stop", *commands), role=role)
            encoder = ContextEncoder(start, "contextual")
            self.assertEqual(provide(start)["context"], "command")
            self.assertEqual(provide(start)["candidates"][0]["features"]["stop"], 1.)
            for command, fields in commands.items():
                for field in fields.split():
                    with self.subTest(command=command, field=field):
                        pending = {"building_type": "bakery"} if field == "site" else {}
                        s = cursor(obs, field, (0,), role=role, type=command, **pending)
                        group = "site" if field == "site" else family
                        self.assertEqual(provide(s)["context"], group)
                        self.assertEqual(encoder.state(s)[:len(CONTEXTS)], tuple(float(k == group) for k in CONTEXTS))
                        self.assertEqual(len(encoder.action(s, 0)), encoder.action_dim)

    def test_storage_observability_and_material_identity(self):
        s = storage()
        enc = ContextEncoder(s, "contextual")
        self.assertEqual(len(set(enc.legal(s))), len(STORAGE_DESCRIPTIONS))
        vectors = {enc.state(storage(last_turn={"lost": {r: 5}})) for r in ("Bread", "Grain", "Stone", "Wood")}
        self.assertEqual(len(vectors), 4)
        self.assertEqual(enc.state(storage(last_turn={"lost": {}})),
                         enc.state(storage(last_turn={"lost": {"Bread": 0}})))
        self.assertNotEqual(enc.state(storage(last_turn={})), enc.state(storage(last_turn={"lost": {}})))
        self.assertNotEqual(enc.state(storage(inventory={})), enc.state(storage(inventory={"stored": {}})))
        inventory = json.loads(s.observation)["inventory"]
        for change in ({"storage_order": ["Bread", "Wood"]}, {"pending": {}}, {"capacity": 19}):
            self.assertNotEqual(enc.state(s), enc.state(storage(inventory=inventory | change)))

    def test_relative_scale_and_boundaries(self):
        s = storage()
        large = storage(inventory=dict(capacity=1000, stored_total=200, stored={"Bread": 200},
                                       storage_order=["Wood", "Bread"], pending={"Wood": 40}),
                        needs_per_turn={"Bread": 500}, last_turn={"lost": {"Bread": 50}})
        absolute = ContextEncoder(s, "contextual")
        self.assertNotEqual(absolute.state(s), absolute.state(large))
        for variant in ("relative", "partitioned"):
            enc = ContextEncoder(s, variant)
            self.assertEqual(enc.state(s), enc.state(large))
            self.assertNotEqual(enc.state(s), enc.state(storage(needs_per_turn={"Bread": 19})))
        for cap, total, expected in ((0, 0, 0), (0, 1, 1), (10, 10, .5), (10, 20, 2/3)):
            case = storage(inventory={"capacity": cap, "stored_total": total}, needs_per_turn={})
            features = provide(case, relative=True)["features"]
            self.assertEqual(features["fullness"], expected)
            self.assertEqual(features["overflow"], total > cap)
            self.assertEqual(features["need.Bread"], 0)

    def test_irrelevant_fields_and_future_data(self):
        s = storage()
        other = storage(turn=200, population=9000, buildings=[{"building_id": 484}],
                        future_reward=77, world={"secret": 99}, other_actors=[{"treasury": 56}])
        other = replace(other, remaining_turns=1, candidates='{"hidden": "diagnostic"}')
        view = provide(s)
        self.assertEqual(view, provide(other))
        self.assertNotEqual(view, provide(replace(s, remaining_commands=1)))
        view["features"].clear()
        self.assertEqual(provide(s), provide(other))

    def test_site_equivalence_variable_width_and_sparse_legality(self):
        def sites(n):
            territory = [dict(position={"x": i, "y": 2}, elevation="plains", moisture="normal",
                              buildable=True) for i in range(n)]
            territory[-1]["moisture"] = "wet"
            obs = dict(territory=territory, building_types=[dict(building_type="plantation",
                       biome_efficiencies={"grassland": 1., "forest": .25})])
            return cursor(obs, "site", tuple(range(n)), type="construct", building_type="plantation")

        s = sites(50)
        enc = ContextEncoder(s, "contextual")
        self.assertEqual(enc.action(s, 0), enc.action(s, 48))
        self.assertNotEqual(enc.action(s, 0), enc.action(s, 49))
        self.assertEqual(len(enc.state(sites(2))), enc.state_dim)
        self.assertEqual(len(enc.legal(s)), 50)
        sparse = replace(s, head=Head(CandidateStage("site", (48, 49), (2, 5), tuple(range(6)))))
        view = provide(sparse)
        self.assertEqual([(c["index"], c["value"]) for c in view["candidates"]], [(2, 48), (5, 49)])
        self.assertEqual(enc.resolve(sparse, enc.action(sparse, 5)), 5)
        self.assertRaises(InvalidChoiceError, enc.action, sparse, 1)
        self.assertEqual(enc.state(sparse), tuple(view["features"].values()))
        self.assertEqual(enc.legal(sparse), tuple(tuple(c["features"].values()) for c in view["candidates"]))
        unrelated = dict(json.loads(s.observation), inventory={"stored": {"Bread": 400}}, gold=55)
        self.assertEqual(provide(s), provide(replace(s, observation=json.dumps(unrelated))))

    def test_selected_building_and_trade_filter(self):
        obs = dict(buildings=[{"building_id": 6, "building_type": "bakery", "current_workers": 2}],
                   building_types=[dict(building_type="bakery", recipes=[
                       dict(id="default", inputs={"Grain": 3}, outputs={"Bread": 5})])],
                   inventory={"stored": {"Grain": 4, "Wood": 6}}, needs_per_turn={"Bread": 10})
        s = cursor(obs, "workers", (0, 5), type="set_building_workers", building_id=6)
        t = cursor(obs, "units", (1, 2), type="order_caravan", resource="Bread")
        enc = ContextEncoder(s, "contextual")
        for material, relevant in (("Wood", False), ("Grain", True)):
            new = json.loads(s.observation)
            new["inventory"]["stored"][material] = 0
            self.assertEqual(enc.state(s) != enc.state(replace(s, observation=json.dumps(new))), relevant)
            self.assertEqual(enc.state(t), enc.state(replace(t, observation=json.dumps(new))))
        self.assertNotEqual(enc.state(s), enc.state(replace(s, observation=json.dumps(dict(obs, workforce={"available": 3})))))
