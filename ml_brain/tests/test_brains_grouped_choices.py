"""Exercise the expanded candidate row format without a bridge fixture."""

import json
from dataclasses import asdict
from pathlib import Path
import unittest

from ml_brain.connection.contracts import DecisionContext, _decode_state
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError
from ml_brain.policies.rl import RLAgent


def values(name, *values):
    return {"name": name, "values": list(values)}


def bounds(name, low, high):
    return {"name": name, "min": low, "max": high}


def reply(*selections):
    return json.dumps({"kind": "selections", "selections": selections})


def numeric(observation, context, *selections):
    values = iter(selections)
    return RLAgent(lambda obs, ctx, stage: stage.options.index(next(values))).decide(observation, context)


class GroupedCandidateChoiceTest(unittest.TestCase):
    def setUp(self):
        self.codec = DecisionCodec()
        self.nation = {"turn": 0, "nation_id": 0, "treasury": 5}
        self.settlement = {
            "turn": 0, "settlement_id": 0, "territory": [],
            "buildings": [{"building_id": 2, "max_workers": 13}],
        }

    def context(self, actions, *, role="nation"):
        candidates = {"construct": [], "construction_limits": {}} if role == "settlement" else {"subsidize": None}
        return DecisionContext(
            0, 0, role, tuple(actions), 0, float("inf"),
            candidates={**candidates, "actions": actions}, decision_contract_version=2,
        )

    def test_grouped_rows_narrow_and_booleans_cannot_alias_integers(self):
        context = self.context({"respond_to_proposal": [
            [values("proposer", 1), values("treaty", "peace"), values("accept", True, False)],
            [values("proposer", 2), values("treaty", "alliance"), values("accept", True)],
        ]})
        selection = {"type": "respond_to_proposal", "proposer": 1, "treaty": "peace", "accept": False}
        result = self.codec.decode_candidates(reply(selection), self.nation, context)
        self.assertEqual(result, {"kind": "actions", "actions": [selection]})
        self.assertEqual(numeric(self.nation, context, *selection.values(), "stop"), result)
        for invalid in (dict(selection, treaty="alliance"), dict(selection, accept=0), dict(selection, proposer=True)):
            with self.subTest(invalid=invalid), self.assertRaises(InvalidChoiceError):
                self.codec.decode_candidates(reply(invalid), self.nation, context)

    def test_tax_and_split_project_numeric_values_into_wire_commands(self):
        context = self.context({
            "set_tax_rate": [[values("rate_percent", 0, 10, 20, 30, 40, 50)]],
            "split_army": [[values("army_id", 2), bounds("unit_index", 0, 6)]],
        })
        tax = {"type": "set_tax_rate", "rate_percent": 30}
        split = {"type": "split_army", "army_id": 2, "unit_index": 6}
        request = self.codec.build_prompt(self.nation, context)
        self.assertIn("decision contract version 2", request.prompt)
        self.assertIn("unit_index", request.response_schema["oneOf"][1]["properties"]["selections"]["items"]["oneOf"][2]["properties"])
        result = self.codec.decode_candidates(reply(tax, split), self.nation, context)
        self.assertEqual(result, {"kind": "actions", "actions": [
            {"type": "set_tax_rate", "rate": 0.3}, {"type": "split_army", "army_id": 2, "units": [6]},
        ]})
        self.assertEqual(numeric(self.nation, context, *tax.values(), *split.values(), "done", "stop"), result)

    def test_grouped_workers_and_market_share_terminal_conversions(self):
        max_price = 2**32 - 1
        context = self.context({
            "set_building_workers": [[values("building_id", 2), values("productivity_percent", 0, 20, 40, 60, 80, 100)]],
            "order_caravan": [
                [values("receiver_id", 6), values("resource", "Wood"), values("side", "sell"),
                 bounds("units", 1, 23), bounds("price_per_unit", 1, max_price)],
            ],
            "clear_market_offers": [[]],
        }, role="settlement")
        workers = {"type": "set_building_workers", "building_id": 2, "productivity_percent": 60}
        caravan = {"type": "order_caravan", "receiver_id": 6, "resource": "Wood", "side": "sell", "units": 23,
                   "price_per_unit": max_price}
        clear = {"type": "clear_market_offers"}
        result = self.codec.decode_candidates(reply(workers, caravan, clear), self.settlement, context)
        self.assertEqual(result, {"kind": "actions", "actions": [
            {"type": "set_building_workers", "building_id": 2, "workers": 8},
            {"type": "order_caravan", "receiver_id": 6,
             "offers": [{key: caravan[key] for key in ("resource", "side", "units", "price_per_unit")}]},
            clear,
        ]})
        self.assertEqual(
            numeric(self.settlement, context, *workers.values(), *caravan.values(), "done", *clear.values(), "stop"),
            result,
        )

    def test_disjoint_integer_domains_stay_compact_and_indexable(self):
        context = self.context({"split_army": [
            [values("army_id", 2), bounds("unit_index", 0, 1_000_000_000)],
            [values("army_id", 2), bounds("unit_index", 2_000_000_000, 2_000_000_001)],
        ]})
        selected = 2_000_000_000
        selections = iter(("split_army", 2, selected, "done", "stop"))

        def select(_, __, stage):
            if stage.parameter == "unit_index":
                self.assertEqual(len(stage.options), 1_000_000_003)
                self.assertNotIn(1_000_000_001, stage.options)
                self.assertEqual(stage.options.index(selected), 1_000_000_001)
            return stage.options.index(next(selections))

        action = RLAgent(select).decide(self.nation, context)["actions"][0]
        self.assertEqual(action["units"], [selected])

    def test_split_rejects_duplicate_indices_and_leaves_one_unit(self):
        context = self.context({"split_army": [[values("army_id", 2), bounds("unit_index", 0, 2)]]})
        for units in ([0, 0], [0, 1, 2]):
            with self.subTest(units=units), self.assertRaises(InvalidChoiceError):
                self.codec.decode_candidates(
                    reply({"type": "split_army", "army_id": 2, "units": units}), self.nation, context,
                )

    def test_wire_requires_consistent_rows_and_preserves_legacy_fields(self):
        fixture = Path(__file__).with_name("fixtures") / "brains" / "turn_contract.json"
        wire = json.loads(fixture.read_text(encoding="utf-8"))[0]["response"]["result"]
        nation = {"subsidize": None}
        sessions = {actor: {"construct": [], "construction_limits": {}} for actor in wire["settlement_observations"]}
        wire["decision_contract"] = {"version": 1, "command_limit": 4, "nations": {"0": nation}, "settlements": sessions}
        self.assertNotIn("actions", asdict(_decode_state(wire).decision_contract)["nations"][0])
        wire["decision_contract"]["version"] = 2
        for settlement in sessions.values():
            settlement["actions"] = {}
        nation["actions"] = {"set_tax_rate": [[values("rate_percent", 0, 10)], [bounds("wrong_name", 20, 30)]]}
        with self.assertRaisesRegex(ValueError, "same ordered parameters"):
            _decode_state(wire)
        nation["actions"]["set_tax_rate"][1][0]["name"] = "rate_percent"
        self.assertEqual(asdict(_decode_state(wire).decision_contract)["nations"][0]["actions"], nation["actions"])
