"""Check shared packet resolution and the additive candidate wire contract."""

import json
from dataclasses import replace
from pathlib import Path
import unittest

from ml_brain.connection.contracts import DecisionContext, _decode_state
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError
from ml_brain.policies.rl import RLAgent


def _reply(*selections):
    return json.dumps({"kind": "selections", "selections": selections})


class CandidateChoiceTest(unittest.TestCase):
    def setUp(self):
        self.codec = DecisionCodec()
        self.settlement = {
            "turn": 0, "settlement_id": 0,
            "territory": [{"position": {"x": x, "y": 1}} for x in range(3)],
        }
        self.construction = DecisionContext(0, 0, "settlement", ("construct",), 0, float("inf"), candidates={
            "construct": [
                {"building_type": "farm", "sites": [0, 1], "limit_group": None},
                {"building_type": "mill", "sites": [1, 2], "limit_group": "mills"},
            ],
            "construction_limits": {"mills": 1},
        })
        self.nation = {"turn": 0, "nation_id": 0, "treasury": 5}
        self.subsidy = DecisionContext(0, 0, "nation", ("subsidize",), 0, float("inf"), candidates={
            "subsidize": {"settlement_ids": [1, 2], "gold_max": 5},
        })

    def test_numeric_domains_and_text_selections_reserve_sites_and_groups_in_order(self):
        first = {"type": "construct", "building_type": "farm", "site": 1}
        second = {"type": "construct", "building_type": "mill", "site": 2}
        stop = {"type": "stop"}
        expected = self.codec.decode_candidates(_reply(first, second, stop), self.settlement, self.construction)
        self.assertEqual(expected["actions"], [
            {"type": "construct", "building_type": "farm", "position": {"x": 1, "y": 1}},
            {"type": "construct", "building_type": "mill", "position": {"x": 2, "y": 1}},
        ])

        script = iter(("construct", "farm", 1, "construct", "mill", 2, "construct", "farm", 0))
        stages = []

        def select(_, __, stage):
            stages.append((stage.parameter, stage.options))
            return stage.options.index(next(script))

        third = {"type": "construct", "building_type": "farm", "site": 0}
        extended = self.codec.decode_candidates(_reply(first, second, third), self.settlement, self.construction)
        self.assertEqual(RLAgent(select).decide(self.settlement, replace(self.construction, command_limit=3)), extended)
        self.assertEqual(stages[5], ("site", (2,)))
        self.assertEqual(stages[7], ("building_type", ("farm",)))

        for invalid in (
            [dict(second, site=0)],
            [first, dict(second, site=1)],
            [second, dict(second, site=1)],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidChoiceError):
                self.codec.decode_candidates(_reply(*invalid), self.settlement, self.construction)

    def test_numeric_packet_owns_its_observation_and_candidate_snapshot(self):
        context = replace(self.construction, command_limit=1)
        choices = iter(("construct", "farm", 0))

        def select(observation, actor, stage):
            observation["territory"][0]["position"]["x"] = 999
            actor.candidates["construct"].clear()
            return stage.options.index(next(choices))

        self.assertEqual(RLAgent(select).decide(self.settlement, context), {"kind": "actions", "actions": [
            {"type": "construct", "building_type": "farm", "position": {"x": 0, "y": 1}},
        ]})

    def test_five_commands_and_stop_use_shared_command_limit(self):
        action = {"type": "subsidize", "settlement_id": 2, "gold": 1}
        stop = {"type": "stop"}
        context = replace(self.subsidy, command_limit=5)
        gold_bounds = []
        values = {"type": "subsidize", "settlement_id": 2, "gold": 1}

        def select(_, __, stage):
            if stage.parameter == "gold":
                gold_bounds.append(stage.options)
            return stage.options.index(values[stage.parameter])

        expected = {"kind": "actions", "actions": [dict(action, resources={})] * 5}
        self.assertEqual(self.codec.decode_candidates(_reply(*([action] * 5), stop), self.nation, context), expected)
        self.assertEqual(RLAgent(select).decide(self.nation, context), expected)
        self.assertEqual(gold_bounds, [range(1, max_gold + 1) for max_gold in range(5, 0, -1)])
        self.assertEqual(RLAgent(lambda *_: 0).decide(self.nation, context), {"kind": "abstain"})
        self.assertEqual(self.codec.decode_candidates(_reply(stop), self.nation, context), {"kind": "abstain"})
        zero = replace(context, command_limit=0)
        self.assertEqual(self.codec.decode_candidates(_reply(stop), self.nation, zero), {"kind": "abstain"})
        for selections, limit in (([action] * 5, 4), ([stop, action], 5), ([action], 0)):
            with self.subTest(selections=selections, limit=limit), self.assertRaises(InvalidChoiceError):
                self.codec.decode_candidates(_reply(*selections), self.nation, replace(context, command_limit=limit))

    def test_decoder_scopes_candidates_and_checks_site_bounds(self):
        fixture = Path(__file__).with_name("fixtures") / "brains" / "turn_contract.json"
        wire = json.loads(fixture.read_text(encoding="utf-8"))[0]["response"]["result"]
        self.assertIsNone(_decode_state(wire).decision_contract)
        kind = wire["settlement_observations"]["0"]["building_types"][0]["building_type"]
        group = {"building_type": kind, "sites": [1], "limit_group": None}
        wire["decision_contract"] = {
            "version": 1, "command_limit": 5,
            "nations": {"0": {"subsidize": {"settlement_ids": [0, 1], "gold_max": 3}}},
            "settlements": {
                "0": {"construct": [group], "construction_limits": {}},
                "1": {"construct": [], "construction_limits": {}},
            },
        }
        decoded = _decode_state(wire).decision_contract
        self.assertEqual(decoded.command_limit, 5)
        self.assertEqual(decoded.settlements[0]["construct"], [group])
        group["sites"] = [999]
        with self.assertRaisesRegex(ValueError, "outside the observed territory"):
            _decode_state(wire)
        del wire["decision_contract"]["settlements"]["0"]
        with self.assertRaisesRegex(ValueError, "candidate actors"):
            _decode_state(wire)
