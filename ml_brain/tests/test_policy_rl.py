"""Sparse discrete heads must mean the same thing for scores, indices and replay."""

from dataclasses import replace
import unittest

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.candidates import InvalidChoiceError
from ml_brain.encoding.rl.numeric import ACTION_TYPES
from ml_brain.policies.rl import MaskedAgent, NumericActionSpace, RLAgent, replay_trace
from ml_brain.policies.space import PolicySpace


class PolicyRLTests(unittest.TestCase):
    def setUp(self):
        self.obs = {
            "turn": 1, "settlement_id": 7, "gold": 3, "nation": {"tax_rate": 0.1},
            "inventory": {"stored": {}}, "projects": [], "next_project_id": 4,
            "buildings": [{"building_type": "farm", "building_id": 30, "max_workers": 3, "requested_workers": 0}],
            "workforce": {"available": 3, "requested": 0},
            "building_types": [{
                "building_type": "farm", "tier": 1, "construction_turns": 2, "max_workers": 3,
                "biome_efficiencies": {"forest": 50, "grassland": 100},
            }],
            "territory": [
                {"position": {"x": i, "y": 2}, "coastal": i == 3, "buildable": True,
                 "occupancy": {"state": "empty"}, "moisture": "normal" if i == 3 else "humid", "elevation": "plains"}
                for i in range(4)
            ],
        }
        self.space = PolicySpace(top_k=2)
        self.context = DecisionContext(
            1, 7, "settlement", ("construct", "set_building_workers", "set_storage_order"), 0, float("inf"),
            command_limit=1, decision_contract_version=3, candidates={
                "construct": [{"building_type": "farm", "sites": [1, 2, 3]}], "construction_limits": {},
                "actions": {
                    "set_building_workers": [[{"name": "building_id", "values": [30]},
                                              {"name": "workers", "min": 0, "max": 3}]],
                    "set_storage_order": [[{"name": "resource", "values": ["Wood", "Bread", "Tools"]}]],
                },
            },
        )

    def test_numeric_scores_ignore_masked_slots_and_indices_reject_them(self):
        command = ACTION_TYPES.index("set_building_workers")

        def score(_, __, stage):
            if stage.parameter == "type":
                return command
            self.assertEqual(stage.parameter, "workers")
            self.assertEqual(stage.slots, (0, 1, 3, 5))
            self.assertEqual(stage.levels[3], 60)
            return [0, 1, 99, 2, 99, 1]

        choice = RLAgent(score, space=self.space).decide(self.obs, self.context)
        self.assertEqual(choice["actions"], [{"type": "set_building_workers", "building_id": 30, "workers": 2}])
        for index in (2, 4):
            selections = iter((command, index))
            with self.assertRaises(InvalidChoiceError):
                NumericActionSpace.choose_packet(self.obs, self.context, lambda *_: next(selections), space=self.space)

    def test_automatic_steps_recorded_and_revalidated(self):
        script = iter((ACTION_TYPES.index("set_building_workers"), 1))
        agent = MaskedAgent(lambda *_: next(script), space=self.space)
        choice, trace = agent.decide_with_trace(self.obs, self.context)
        self.assertEqual([item.value for item in trace], ["set_building_workers", 30, 1])
        self.assertEqual(trace[-1].head.mask(), (True, True, False, True, False, True))
        self.assertEqual(choice, replay_trace(self.obs, self.context, trace, space=self.space))
        self.obs["workforce"]["available"] = 1
        with self.assertRaises(InvalidChoiceError):
            replay_trace(self.obs, self.context, trace, space=self.space)

    def test_rounding_to_zero_does_not_move_remaining_workers_to_lower_slots(self):
        self.obs["buildings"][0]["max_workers"] = 2
        self.obs["building_types"][0]["max_workers"] = 2
        self.context.candidates["actions"]["set_building_workers"][0][1]["max"] = 2
        script = iter((ACTION_TYPES.index("set_building_workers"), 2))
        agent = MaskedAgent(lambda *_: next(script), space=self.space)
        choice, trace = agent.decide_with_trace(self.obs, self.context)
        self.assertEqual(trace[-1].head.valid_indices, (0, 2, 4))
        self.assertEqual(choice["actions"][0]["workers"], 1)

    def test_storage_names_have_stable_slots_after_deduplication(self):
        script = iter((ACTION_TYPES.index("set_storage_order"), 5))
        choice, trace = MaskedAgent(lambda *_: next(script), space=self.space).decide_with_trace(self.obs, self.context)
        self.assertEqual(trace[-1].head.valid_indices, (0, 1, 5))
        self.assertEqual(trace[-1].value, "military_first")
        self.assertEqual(choice["actions"][0]["order"], ["Tools", "Wood", "Bread"])
        self.assertEqual(choice, replay_trace(self.obs, self.context, trace, space=self.space))

    def test_ranked_site_joins_features_by_observed_id_and_recomputes_after_claim(self):
        context = replace(self.context, command_limit=2)
        seen = []

        def select(encoded, head, history):
            if head.stage.parameter == "type":
                return ACTION_TYPES.index("construct")
            self.assertEqual(history[-1].value, "farm")
            sites = encoded.matrices[2]
            row = sites.ids.index(head.value(0))
            seen.append((head.stage.options, sites.rows[row][sites.columns.index("coastal")]))
            return 0

        agent = MaskedAgent(select, space=self.space)
        choice, trace = agent.decide_with_trace(self.obs, context)
        self.assertEqual(seen, [((3, 1), 1.0), ((1, 2), 0.0)])
        self.assertEqual([action["position"]["x"] for action in choice["actions"]], [3, 1])
        self.assertEqual(choice, replay_trace(self.obs, context, trace, space=self.space))
        with self.assertRaises(InvalidChoiceError):
            replay_trace(self.obs, context, trace, space=PolicySpace(top_k=None))

    def test_legacy_bins_and_discrete_configuration_are_mutually_exclusive(self):
        with self.assertRaises(ValueError):
            RLAgent(lambda *_: 0, bins=5, space=self.space).decide(self.obs, self.context)
