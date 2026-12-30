"""Offline V3 projection tests. All concrete transitions pass through CandidatePacket."""

from struct import pack, unpack
from unittest import TestCase

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.candidates import InvalidChoiceError
from ml_brain.policies.discretization import policy_packet
from ml_brain.encoding.rl.numeric import Head
from ml_brain.policies.space import PolicySpace


def _values(name, *values):
    return {"name": name, "values": list(values)}


def _interval(name, low, high):
    return {"name": name, "min": low, "max": high}


def _packet(role, actions, *, space=PolicySpace(), **observation):
    if role == "nation":
        candidates = {"subsidize": None}
        observation.setdefault("treasury", 0)
    else:
        candidates = {"construct": [], "construction_limits": {}, "caravan_slots": 2}
        observation.update(territory=[], building_types=[], projects=[], next_project_id=1)
        observation.setdefault("buildings", [])
    context = DecisionContext(4, 17, role, tuple(actions), 2026, float("inf"), 5,
                              dict(candidates, actions=actions), 3)
    return policy_packet({"turn": 4, f"{role}_id": 17, **observation}, context, space)


def _trade(gold=20, wood=10, *, market=(), prices=(0, 2**32 - 1), space=PolicySpace()):
    offer = [_values("resource", "Wood", "Stone"), _values("side", "buy", "sell"),
             _interval("units", 1, 100), _interval("price_per_unit", *prices)]
    return _packet("settlement", {
        "publish_market_offers": [offer],
        "order_caravan": [[_values("receiver_id", 201, 202), *offer]],
        "clear_market_offers": [[]],
    }, space=space, inventory={"stored": {"Wood": wood}}, gold=gold,
        trade={"limits": {"open_offer_units": 100, "offer_slots": 4}, "market_offers": market})


def _after(packet, *values):
    for value in values:
        packet.choose(value)
    return packet.stage


class DiscreteParametersTest(TestCase):
    def test_tax_binary32_control_and_unreachable_domain(self):
        actions = {"set_tax_rate": [[_interval("rate_bits", 0, 0x3f800000)],
                                    [_values("rate_bits", 0x80000000)]]}
        control = _after(_packet("nation", actions, space=None), "set_tax_rate")
        self.assertIn(0x3f800000, control.options)
        self.assertIn(0x80000000, control.options)
        bits = tuple(unpack(">I", pack(">f", x))[0] for x in (0, .1, .2, .3, .4, .5))
        ablation = _packet("nation", actions, space=PolicySpace(quantities=False))
        self.assertEqual(_after(ablation, "set_tax_rate").options, bits)
        for value in bits:
            packet = _packet("nation", actions)
            stage = _after(packet, "set_tax_rate")
            self.assertEqual(stage.options, bits)
            self.assertEqual(stage.levels, (0, 10, 20, 30, 40, 50))
            with self.assertRaises(InvalidChoiceError):
                packet.choose(0x3f800000)
            packet.choose(value)
            self.assertEqual(pack(">f", packet.choice()["actions"][0]["rate"]), pack(">I", value))
        masked = _packet("nation", {"set_tax_rate": [[_values("rate_bits", 0x3f800000)]]})
        self.assertEqual(masked.stage.options, ("stop",))

    def test_workers_use_building_maximum_and_subtract_prior_requests(self):
        actions = {"set_building_workers": [[_values("building_id", 23, 801), _interval("workers", 0, 50)]]}
        buildings = [{"building_id": i, "building_type": "farm", "max_workers": 50, "requested_workers": 0}
                     for i in (23, 801)]
        packet = _packet("settlement", actions, buildings=buildings, workforce={"available": 55, "requested": 0})
        self.assertEqual(_after(packet, "set_building_workers").options, (23, 801))
        self.assertEqual(_after(packet, 801).options, (0, 10, 20, 30, 40, 50))
        self.assertEqual(_after(packet, 40, "set_building_workers", 23).options, (0, 10))
        self.assertEqual(_after(packet, 10, "set_building_workers", 801).options, (0, 10, 20, 30, 40))
        # A conflicting second assignment cannot release the first reservation.
        self.assertEqual(_after(packet, 0, "set_building_workers", 23).options[-1], 10)

    def test_recruitment_rounding_sparse_slots_and_exhaustion(self):
        packet = _packet("nation", {"recruit_units": [
            [_values("settlement_id", 75), _values("unit", "levy"), _interval("units", 1, 5)],
            [_values("settlement_id", 99), _values("unit", "levy"), _interval("units", 1, 2)],
        ]})
        self.assertEqual(_after(packet, "recruit_units", 75, "levy").options, (1, 2, 3, 4, 5))
        # 10% and 20% both yield 1. The 40% slot still means 40%.
        self.assertEqual(Head(packet.stage).mask(), (True, False, True, True, True, True))
        self.assertEqual(_after(packet, 4, "recruit_units", 75, "levy").options, (1,))
        self.assertEqual(_after(packet, 1, "recruit_units").options, (99,))
        self.assertEqual(_after(packet, 99, "levy").options, (1, 2))
        self.assertEqual(_after(packet, 2).options, ("stop",))

    def test_subsidy_zero_gold_and_remaining_balances(self):
        actions = {"subsidize": [[_values("settlement_id", 8), _interval("gold", 0, 100),
                                  _values("resource", "Wood"), _interval("amount", 1, 25)]]}
        packet = _packet("nation", actions, treasury=100, stock={"Wood": 25},
                         settlements=[{"settlement_id": 8, "free_capacity": 100, "gold": 0}])
        self.assertEqual(_after(packet, "subsidize", 8).options, (0, 10, 20, 40, 60, 80, 100))
        self.assertEqual(_after(packet, 0).options, ("add",))
        self.assertEqual(_after(packet, "add", "Wood").options, (3, 5, 10, 15, 20, 25))
        self.assertEqual(_after(packet, 20, "done", "subsidize", 8, 80, "add", "Wood").options,
                         (1, 2, 3, 4, 5))
        self.assertEqual(_after(packet, 5, "done", "subsidize", 8).options, (2, 4, 8, 12, 16, 20))
        self.assertEqual(_after(packet, 20, "done").options, ("stop",))


class DiscreteTradeTest(TestCase):
    def test_publication_replaces_quote_and_reserves_stock(self):
        standing = {"resource": "Wood", "side": "sell", "units": 10, "price_per_unit": 8}
        packet = _trade(gold=0, market=[standing])
        self.assertNotIn("order_caravan", packet.stage.options)
        self.assertEqual(_after(packet, "publish_market_offers").options, ("Wood",))
        self.assertEqual(_after(packet, "Wood").options, ("sell",))
        self.assertEqual(_after(packet, "sell").options, (1, 2, 4, 6, 8, 10))
        self.assertEqual(_after(packet, 6).options, (1, 2, 3, 5, 8, 13, 20, 32, 50, 80, 100))
        self.assertEqual(_after(packet, 100).parameter, "type")
        self.assertEqual(_after(packet, "order_caravan", 201, "Wood", "sell").options[-1], 4)
        self.assertNotIn("order_caravan", _after(packet, 4, 2).options)
        publication, first = packet.choice()["actions"]
        self.assertEqual(publication["offers"], [dict(standing, units=6, price_per_unit=100)])
        self.assertEqual(first, {"type": "order_caravan", "receiver_id": 201,
                                 "offers": [dict(standing, units=4, price_per_unit=2)]})

    def test_clear_releases_stock_and_caravans_consume_separate_slots(self):
        standing = {"resource": "Wood", "side": "sell", "units": 10, "price_per_unit": 8}
        packet = _trade(gold=0, market=[standing])
        self.assertIn("order_caravan", _after(packet, "clear_market_offers").options)
        _after(packet, "order_caravan", 201, "Wood", "sell", 4, 2)
        self.assertEqual(_after(packet, "order_caravan", 202, "Wood", "sell").options[-1], 6)
        self.assertNotIn("order_caravan", _after(packet, 1, 1).options)
        clear, _, second = packet.choice()["actions"]
        self.assertEqual(clear, {"type": "clear_market_offers"})
        self.assertEqual(second["offers"], [dict(standing, units=1, price_per_unit=1)])

    def test_market_reservation_is_capped_by_opening_limits(self):
        standing = {"resource": "Wood", "side": "sell", "units": 150, "price_per_unit": 8}
        packet = _trade(gold=0, wood=150, market=[standing])
        self.assertEqual(_after(packet, "order_caravan", 201, "Wood", "sell").options[-1], 50)

    def test_buy_price_depends_on_volume_and_remaining_gold(self):
        packet = _trade(wood=0)
        self.assertEqual(_after(packet, "order_caravan", 201, "Stone").options, ("buy",))
        self.assertEqual(_after(packet, "buy").options, (2, 4, 8, 12, 16, 20))
        self.assertEqual(_after(packet, 4).options, (1, 2, 3, 5))
        for unavailable in (0, 4, 8):
            with self.assertRaises(InvalidChoiceError):
                packet.choose(unavailable)
        self.assertEqual(_after(packet, 5).options, ("stop", "clear_market_offers"))

    def test_price_domain_prunes_empty_branches_and_preserves_level_slots(self):
        self.assertEqual(_trade(prices=(6, 7)).stage.options, ("stop", "clear_market_offers"))
        packet = _trade(gold=7, prices=(6, 14))
        self.assertEqual(_after(packet, "publish_market_offers").options, ("Wood",))
        self.assertEqual(_after(packet, "Wood").options, ("sell",))
        stage = _after(packet, "sell", 10)
        self.assertEqual(stage.options, (8, 13))
        self.assertEqual(Head(stage).valid_indices, (4, 5))

    def test_control_can_still_append_multiple_items_and_offer_zero(self):
        packet = _trade(space=None)
        self.assertIn("done", _after(packet, "publish_market_offers").options)
        self.assertIn("add", _after(packet, "add", "Wood", "sell", 2, 0).options)
        _after(packet, "add", "Stone", "buy", 1, 1, "done")
        self.assertEqual(len(packet.choice()["actions"][0]["offers"]), 2)

    def test_single_caravan_ablation_cannot_end_with_unfunded_buy(self):
        packet = _trade(gold=1, wood=0, space=PolicySpace(prices=False))
        stage = _after(packet, "order_caravan", 201, "Wood", "buy", 1)
        self.assertEqual(len(stage.options), 1)
        self.assertEqual(stage.options[0], 1)
        self.assertEqual(_after(packet, 1).parameter, "type")
