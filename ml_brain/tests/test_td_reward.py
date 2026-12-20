"""Economic reward v1. The fixture mirrors Rust's sparse allocation grants."""

from math import isfinite
import unittest

from ml_brain.contracts import TurnResponse, TurnState
from ml_brain.episodes.reward import RewardCalculator


def town(size, bread, wood):
    return dict(population=size, gold=size * 5, happiness=60, buildings=[], last_turn=dict(
        population_required={"Bread": 10 * size, "Wood": 5 * size},
        population_consumed={"Bread": bread, "Wood": wood},
        happiness=dict(demographics=dict(opening_population=size, grew=0, emigrated=0),
                       gold_income=0),
        market_trades=0, produced={},
    ))


def state(turn, towns, treasury=0):
    nation = dict(settlements=[dict(settlement_id=i) for i in towns], treasury=treasury,
                  last_turn=None)
    return TurnState(turn, 100, False, {1: nation}, towns, (), ())


class RewardTest(unittest.TestCase):
    def setUp(self):
        self.opening = state(0, {1: town(1, 0, 0), 2: town(3, 0, 0)})
        self.towns = {1: town(1, 0, 5), 2: town(3, 30, 0)}
        self.calc = RewardCalculator(10, 1)

    def score(self, treasury=0, extinct=False):
        result = TurnResponse(state(1, self.towns, treasury), (), (),
                              dict(extinct_nation_ids=[1] if extinct else [], owner_changes=[]))
        return self.calc(self.opening, result, 1, 4)

    def test_population_weights_and_real_demand(self):
        a = self.score()
        self.assertEqual(a["coverage"], {"Bread": 0.75, "Wood": 0.25})
        self.assertEqual(a["n"], 0.375)
        self.assertAlmostEqual(a["reward"], 0.5 * (0.5**0.30 * 0.375**0.45 + 0.375))
        self.towns = dict(reversed(self.towns.items()))
        self.assertEqual(a, self.score())
        self.towns[1]["population"] = 2
        # Demographic change does not change the consumption weights.
        self.assertEqual(a["coverage"], self.score()["coverage"])
        del self.towns[1]["last_turn"]["population_required"]["Bread"]
        self.assertEqual(self.score()["coverage"]["Bread"], 1.0)

    def test_transfer_and_saturation(self):
        a = self.score()
        self.towns[1]["gold"] -= 5
        b = self.score(5)
        self.assertEqual(a["reward"], b["reward"])
        self.assertEqual((b["treasury"], b["settlement_gold"], b["gold"]), (5, 15, 20))
        self.assertLess(b["reward"], self.score(25)["reward"])
        self.assertEqual(self.score(25)["reward"], self.score(2**64 - 1)["reward"])

    def test_sparse_grants_no_demand_and_missing_telemetry(self):
        for s in self.towns.values():
            s["last_turn"]["population_consumed"] = {}
            s["last_turn"]["produced"] = {"Bread": 100000}
        self.assertEqual(self.score(5000)["reward"], 0)
        self.assertFalse(self.score()["no_demand"])
        for s in self.towns.values():
            s["last_turn"]["population_required"] = {}
        self.assertTrue(self.score()["no_demand"])
        self.assertEqual(self.score()["n"], 0)
        del self.towns[2]["last_turn"]["population_consumed"]
        with self.assertRaises(ValueError):
            self.score()

    def test_losses_zero_and_extinction(self):
        del self.towns[2]
        a = self.score()
        self.assertEqual((a["lost_settlements"], a["population_ratio"], a["p"]), (1, 0.25, 0.25))
        self.assertEqual(self.score(extinct=True)["reward"], 0)
        self.towns[1] = town(0, 0, 0)
        for mode in ("gold", "sum", "geometric", "balanced"):
            self.calc = RewardCalculator(mode=mode)
            self.assertEqual(self.score(1000)["reward"], 0)

    def test_ablation_and_bounds(self):
        for mode, value in (("gold", 0.5), ("sum", 0.56875),
                            ("geometric", 0.5**0.3 * 0.375**0.45)):
            self.calc = RewardCalculator(10, 1, mode)
            self.assertAlmostEqual(self.score()["reward"], value)
        for s in self.towns.values():
            s["last_turn"]["population_consumed"] = {"Bread": 90, "Wood": 90}
            s["gold"] = 0
        self.calc = RewardCalculator(10, 1)
        self.assertEqual(self.score()["reward"], 0)
        self.assertEqual(self.score(40)["reward"], 1)
        self.assertTrue(isfinite(self.score()["reward"]))
        self.towns[2]["last_turn"]["population_consumed"]["Wood"] = float("nan")
        with self.assertRaises(ValueError):
            self.score()

    def test_bad_config(self):
        for options in (dict(g_target=0), dict(p_target=float("inf")), dict(mode="invalid"),
                        dict(weights=(1, 0, 0)), dict(minimum_share=float("nan"))):
            with self.assertRaises(ValueError):
                RewardCalculator(**options)

    def test_market_executions_once_at_host_and_by_national_direction(self):
        towns = {i: town(1, 10, 5) for i in (1, 2, 3)}
        for t in towns.values():
            t["last_turn"].update(lost={}, market_trade_units={})
        towns[1]["last_turn"].update(
            market_trades=2, market_trade_units={"Wood": 3, "Bread": 7}, lost={"Wood": 2},
            market_executions=[dict(caravan_sender_id=2, resource="Wood", units=3, side="sell"),
                               dict(caravan_sender_id=3, resource="Bread", units=7, side="sell")])
        towns[3]["last_turn"].update(
            market_trades=1, market_trade_units={"Stone": 5},
            market_executions=[dict(caravan_sender_id=1, resource="Stone", units=5, side="sell")],
            # A mirrored return from a different host is deliberately not another execution.
            caravans_returned=[dict(trades=[dict(resource="Bread", units=7, side="buy")])])
        nations = {owner: dict(settlements=[dict(settlement_id=i) for i in ids], treasury=0,
                               last_turn=dict(decree_upkeep=dict(gold_paid=0),
                                              military=dict(upkeep=dict(gold_paid=0)),
                                              taxes=dict(stock_lost={"Wood": 1} if owner == 1 else {})))
                   for owner, ids in ((1, (1, 2)), (2, (3,)))}
        closing = TurnState(1, 100, False, nations, towns, (), ())
        response = TurnResponse(closing, (), (), dict(extinct_nation_ids=[], owner_changes=[]))
        first = self.calc(closing, response, 1, 2)
        second = self.calc(closing, response, 2, 1)
        self.assertEqual(first["internal_market_trades"], 1)
        self.assertEqual(first["external_market_trades_host"], 1)
        self.assertEqual(first["market_trade_units_by_good"], {"Wood": 3, "Bread": 7})
        self.assertEqual(first["external_export_units_by_good"], {"Bread": 7})
        self.assertEqual(first["external_import_units_by_good"], {"Stone": 5})
        self.assertEqual(second["external_export_units_by_good"], {"Stone": 5})
        self.assertEqual(second["external_import_units_by_good"], {"Bread": 7})
        self.assertEqual(first["market_trades"] + second["market_trades"], 3)
        self.assertEqual(sum(sum(row["market_trade_units_by_good"].values()) for row in (first, second)), 15)
        self.assertEqual(first["material_losses_by_good"], {"Wood": 3})
        self.assertTrue(first["loss_detail_complete"])
        self.assertTrue(first["trade_detail_complete"])
        del towns[3]["last_turn"]["market_executions"]  # older bridge
        first = self.calc(closing, response, 1, 2)
        self.assertFalse(first["trade_detail_complete"])
        self.assertIsNone(first["external_import_units_by_good"])
        self.assertEqual(first["market_trade_units_by_good"], {"Wood": 3, "Bread": 7})
        towns[3]["last_turn"]["market_executions"] = []
        with self.assertRaisesRegex(ValueError, "execution count"):
            self.calc(closing, response, 1, 2)
