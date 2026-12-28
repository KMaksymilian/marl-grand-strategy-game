"""Direction, knowledge, execution and budget regressions for economic-v2."""
import json
from unittest import TestCase

from ml_brain.policies.trade import features, opportunities, snapshots
from ml_brain.policies.space import PolicySpace
from ml_brain.tests.test_discretization import _trade, _after


def market(partner, side="sell", price=7, turn=4, resource="Wood", units=3):
    return dict(market=partner, observed_turn=turn, offers={
        resource: dict(side=side, units=units, unit_price_limit=price)})


def observation(*markets):
    return dict(turn=4, trade=dict(known_markets=list(markets)), economic_forecast=dict(
        resources=dict(Wood=dict(current_stock=8, expected_shortage=4, feasible_output=0),
                       Stone=dict(current_stock=0, expected_surplus=6, feasible_output=10)),
        summary=dict(gold=5, capacity=10, expected_stored_total=10)))


def vector(obs, partner=1, side="buy", resource="Wood", price=10):
    return features(obs, snapshots(obs), dict(receiver_id=partner, side=side,
                    resource=resource, units=3, price_per_unit=price), slots=1, cargo=3)


class OpportunityTest(TestCase):
    def test_sightings_and_conditional_midpoint(self):
        obs = observation(market(1, turn=1), market(2, price=9), market(3, resource="Stone"))
        old, fresh = vector(obs), vector(obs, 2)
        self.assertGreater(old["trade.age"], fresh["trade.age"])
        self.assertLess(old["trade.rank"], fresh["trade.rank"])
        self.assertEqual(0., vector(obs, 2, price=7)["trade.estimate"])
        self.assertEqual(old["trade.estimate"], vector(obs, price=9)["trade.estimate"])
        self.assertGreater(old["trade.estimate"], 0.)
        self.assertFalse(old["trade.affordable"])
        self.assertFalse(old["trade.free"])
        self.assertTrue(old["trade.shortage"])
        self.assertTrue(vector(obs, resource="Stone")["trade.surplus"])
        self.assertFalse(vector(obs, side="sell")["trade.opposite"])
        self.assertFalse(vector(obs, 3)["trade.offer_known"])
        self.assertTrue(vector(obs, 3)["trade.market_known"])
        self.assertFalse(vector(obs, 9)["trade.market_known"])
        self.assertTrue(all(0 <= x <= 1 for x in old.values()))

    def test_buyers_reversed_rank_and_renumbering(self):
        obs = observation(market(1, "buy", 5), market(2, "buy", 9))
        high = vector(obs, 2, "sell", price=5)
        self.assertLess(high["trade.rank"], vector(obs, 1, "sell")["trade.rank"])
        self.assertTrue(high["trade.crosses"])
        changed = observation(market(99, "buy", 9), market(2, "buy", 5))
        self.assertEqual(high, vector(changed, 99, "sell", price=5))
        self.assertEqual(vector(obs, 1, "sell"), vector(changed, 2, "sell"))

    def test_quota_dedup_exploration_and_forbidden(self):
        obs = observation(*[market(i, price=3) for i in range(1, 21)])
        obs["trade_partners"] = [dict(settlement_id=1, trade_allowed=False)]
        legal = [(i, "Wood", "buy") for i in range(1, 22)]
        top = opportunities(obs, legal + legal, 12)
        self.assertEqual(len(top), 12)
        self.assertEqual(top, opportunities(obs, reversed(legal), 12))
        self.assertEqual(len(opportunities(obs, legal, None)), 20)
        self.assertIn(21, [json.loads(v)[0] for v in top])
        self.assertEqual(opportunities(obs, legal[:1], 12), ())
        self.assertEqual(opportunities(obs, [], 12), ())

    def test_compound_caravan_and_market_anchors(self):
        packet = _trade(gold=100, space=PolicySpace(version="economic-v2", single_offer=False))
        packet.obs["trade"]["known_markets"] = [market(201, "buy")]
        stage = _after(packet, "order_caravan")
        self.assertEqual(stage.parameter, "opportunity")
        first = next(v for v in stage.options if json.loads(v) == [201, "Wood", "sell"])
        self.assertIn(3, _after(packet, first).options)
        self.assertIn(7, _after(packet, 3).options)
        _after(packet, 7, "add", "Stone", "buy", 10, 2, "done")
        action = packet.choice()["actions"][0]
        self.assertEqual(action["receiver_id"], 201)
        self.assertEqual(len(action["offers"]), 2)

    def test_new_item_clears_previous_price_and_retains_partner(self):
        from ml_brain.policies.candidates import CandidateStage
        from ml_brain.policies.encoding.dynamic import _pending
        from ml_brain.policies.numeric import Head, Selection
        from ml_brain.policies.sequential import DecisionState

        def head(name, option):
            return Head(CandidateStage(name, (option,)))

        fields = [("type", "order_caravan"), ("opportunity", '[201,"Wood","sell"]'),
                  ("units", 3), ("price_per_unit", 7), ("more", "add"), ("resource", "Stone")]
        state = DecisionState("settlement", 1, "{}", "{}", head("side", "buy"), 1, 1,
                              history=tuple(Selection(h, h.valid_indices[0]) for k, v in fields for h in [head(k, v)]))
        self.assertEqual(_pending(state), dict(type="order_caravan", resource="Stone", receiver_id=201))

    def test_publish_success_with_and_without_market(self):
        for markets in ([], [market(202, "buy")]):
            packet = _trade(space=PolicySpace(version="economic-v2", single_offer=False))
            packet.obs["trade"]["known_markets"] = markets
            stage = _after(packet, "publish_market_offers", "add", "Wood", "sell", 2)
            self.assertEqual(7 in stage.options, bool(markets))
            _after(packet, 5, "done")
            self.assertEqual(packet.choice()["actions"][0]["offers"][0]["units"], 2)
