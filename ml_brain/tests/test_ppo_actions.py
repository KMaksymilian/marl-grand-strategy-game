import unittest

from marl_env.ppo_actions import ACTION_NAMES, decode_action


def observation():
    return {
        "settlement_id": 8,
        "gold": 0,
        "inventory": {"stored": {"Wood": 4_000}, "storage_order": ["Wood", "Grain"]},
        "needs_per_turn": {"Grain": 3_000, "Wood": 500},
        "buildings": [{"building_id": 4, "building_type": "farm", "max_workers": 10}],
        "projects": [{"project_id": 6}],
        "trade_partners": [
            {"settlement_id": 3, "trade_allowed": False},
            {"settlement_id": 9, "trade_allowed": True},
        ],
        "territory": [{"position": {"x": 1, "y": 2}, "buildable": True}],
        "building_types": [
            {
                "building_type": "farm",
                "tier": 1,
                "recipes": [{"id": "grow", "outputs": {"Grain": 50}}],
            },
            {
                "building_type": "farm_large",
                "tier": 2,
                "recipes": [{"id": "grow", "outputs": {"Grain": 100}}],
            },
        ],
    }


class PilotActionTest(unittest.TestCase):
    def test_fixed_slots_cover_every_command_and_no_op(self):
        state = observation()
        batches = [decode_action(index, state) for index in range(len(ACTION_NAMES))]
        self.assertEqual(len(ACTION_NAMES), len(set(ACTION_NAMES)))
        self.assertEqual(batches[0], [])
        self.assertTrue(all(len(batch) == 1 for batch in batches[1:]))
        self.assertEqual(
            {batch[0]["type"] for batch in batches[1:]},
            {
                "construct", "upgrade", "cancel_project", "set_building_workers",
                "set_storage_order", "publish_market_offers", "clear_market_offers",
                "order_caravan", "demolish", "set_building_recipe",
            },
        )

    def test_parameters_are_local_without_filtering_rejection_risks(self):
        state = observation()

        def action(name):
            return decode_action(ACTION_NAMES.index(name), state)[0]

        order = action("caravan_buy_deficit_large")
        self.assertEqual(order["receiver_id"], 3)
        self.assertEqual(
            order["offers"], [{"resource": "Grain", "side": "buy", "units": 1_000, "price_per_unit": 4}]
        )
        self.assertEqual(action("caravan_buy_deficit_last_partner")["receiver_id"], 9)
        self.assertEqual(action("publish_surplus_small")["offers"][0]["resource"], "Wood")
        self.assertEqual(action("staff_first_building_half")["workers"], 5)
        self.assertEqual(action("upgrade_first_building")["building_type"], "farm_large")
        self.assertEqual(action("recipe_first")["recipe_id"], "grow")
        self.assertEqual(action("storage_order_needs_first")["order"], ["Grain", "Wood"])

    def test_absent_targets_still_emit_raw_commands(self):
        state = observation()
        for field in ("buildings", "projects", "trade_partners", "territory", "building_types"):
            state[field] = []
        batches = [decode_action(index, state) for index in range(len(ACTION_NAMES))]
        self.assertTrue(all(len(batch) == 1 for batch in batches[1:]))
        self.assertEqual(
            batches[ACTION_NAMES.index("cancel_first_project")][0]["project_id"], 2**32 - 1
        )
        self.assertEqual(
            batches[ACTION_NAMES.index("caravan_buy_deficit_small")][0]["receiver_id"], 8
        )
        for invalid in (-1, len(ACTION_NAMES), True):
            with self.assertRaises(ValueError):
                decode_action(invalid, state)
