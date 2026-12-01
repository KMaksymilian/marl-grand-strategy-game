import unittest

from marl_env.metrics import shrinking_basket_warnings, summarize_turn


def observation(
    turn, population, demand, *, consumed=None, missing=(), happiness=None
):
    last_turn = None
    if consumed is not None:
        last_turn = {
            "population_consumed": consumed,
            "missing_needs": missing,
            "produced": {"Wood": 500},
            "lost": {"Grain": 3},
            "trade_received": {"Bread": 70},
            "market_trades": 2,
            "market_trade_units": {"Bread": 25},
        }
    return {
        "turn": turn,
        "population": population,
        "happiness": happiness,
        "needs_per_turn": demand,
        "last_turn": last_turn,
    }


class TurnMetricsTests(unittest.TestCase):
    def test_reward_uses_opening_demand_and_preserves_material_units(self):
        opening = {
            1: observation(0, 100, {"Wood": 1000, "Fish": 1}),
            2: observation(0, 20, {}),
        }
        closing = {
            1: observation(
                1, 120, {"Wood": 1200, "Fish": 1},
                consumed={"Wood": 1500}, missing=("Fish",), happiness=43,
            ),
            2: observation(1, 20, {}, consumed={}),
        }
        outcomes = {
            1: [
                {"outcome": {"status": "applied"}},
                {"outcome": {"status": "rejected"}},
                {"outcome": {"status": "applied"}},
            ],
        }
        result = summarize_turn(opening, opening, closing, outcomes)
        # Wood is capped at complete fulfillment, Fish contributes zero, and
        # the settlement with no active demand is not rewarded.
        self.assertEqual(result.settlements[1].fulfillment, 0.5)
        self.assertEqual(result.settlements[2].fulfillment, 0)
        self.assertEqual(result.reward, 0.25)
        self.assertEqual(result.submitted_actions, 3)
        self.assertEqual(result.rejected_actions, 1)
        self.assertEqual(result.rejection_rate, 1 / 3)
        self.assertEqual(result.settlements[1].produced, {"Wood": 500})
        self.assertEqual(result.settlements[1].lost, {"Grain": 3})
        self.assertEqual(result.settlements[1].trade_received, {"Bread": 70})
        self.assertEqual(result.settlements[1].market_trade_units, {"Bread": 25})
        self.assertEqual(result.settlements[1].market_trade_count, 2)
        self.assertEqual(result.settlements[1].happiness, 43)
        self.assertTrue(result.settlements[1].shortage)

    def test_pilot_catches_reward_gain_from_shrinking_basket(self):
        initial = {1: observation(0, 100, {"Wood": 100, "Bread": 100})}
        smaller = {1: observation(1, 99, {"Wood": 99}, consumed={"Wood": 100})}
        recovered_stock = {
            1: observation(2, 99, {"Wood": 99}, consumed={"Wood": 99})
        }

        before = summarize_turn(initial, initial, smaller)
        after = summarize_turn(initial, smaller, recovered_stock)
        self.assertEqual(before.reward, 0.5)
        self.assertEqual(after.reward, 1.0)
        self.assertLess(
            after.settlements[1].fixed_basket_fulfillment,
            before.settlements[1].fixed_basket_fulfillment,
        )
        self.assertEqual(shrinking_basket_warnings(before, after), (1,))
        self.assertIsNone(after.rejection_rate)

    def test_pilot_does_not_flag_a_genuine_gain_on_the_fixed_basket(self):
        initial = {1: observation(0, 100, {"Wood": 100, "Bread": 100})}
        smaller = {1: observation(1, 99, {"Wood": 99, "Bread": 99}, consumed={})}
        better = {
            1: observation(2, 99, {"Wood": 99, "Bread": 99}, consumed={"Bread": 99})
        }
        before = summarize_turn(initial, initial, smaller)
        after = summarize_turn(initial, smaller, better)
        self.assertGreater(after.reward, before.reward)
        self.assertEqual(shrinking_basket_warnings(before, after), ())

    def test_rejects_wrong_cohort_and_observations_without_a_completed_turn(self):
        initial = {1: observation(0, 100, {"Wood": 100})}
        with self.assertRaisesRegex(ValueError, "fixed settlement cohort"):
            summarize_turn(initial, initial, {})
        with self.assertRaisesRegex(ValueError, "one completed turn"):
            summarize_turn(initial, initial, initial)


if __name__ == "__main__":
    unittest.main()
