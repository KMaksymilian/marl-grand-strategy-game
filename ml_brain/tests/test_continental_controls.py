import unittest
from types import SimpleNamespace

from ml_brain.scripts.continental_controls import LoggingCamp, SurplusGrain


class LoggingCampTest(unittest.TestCase):
    def test_selects_highest_access_among_legal_logging_sites(self):
        observation = {"turn": 0, "buildings": [],
                       "territory": [{"position": p, "access_efficiency": p} for p in (1, 0, 3)]}
        context = SimpleNamespace(allowed_action_types=["construct"], candidates={"construct": [
            {"building_type": "sawmill", "sites": [2]},
            {"building_type": "logging_camp", "sites": [1, 0]}]})
        action, = LoggingCamp().decide(observation, context)["actions"]
        self.assertEqual(action, dict(type="construct", building_type="logging_camp", position=1))

    def test_requests_capacity_only_for_active_understaffed_camp(self):
        camp = dict(building_type="logging_camp", building_id=5, requested_workers=0,
                    max_workers=50, active=False)
        observation = {"turn": 1, "buildings": [camp]}
        context = SimpleNamespace(allowed_action_types=["set_building_workers"])
        policy = LoggingCamp()
        self.assertEqual(policy.decide(observation, context)["kind"], "abstain")
        camp["active"] = True
        self.assertEqual(policy.decide(observation, context)["actions"],
                         [dict(type="set_building_workers", building_id=5, workers=50)])
        camp["requested_workers"] = 50
        self.assertEqual(policy.decide(observation, context)["kind"], "abstain")


class SurplusGrainTest(unittest.TestCase):
    def decide(self, grain, needs, limit, offers=(), allowed=("publish_market_offers", "clear_market_offers")):
        observation = {"inventory": {"stored": {"Grain": grain}}, "needs_per_turn": {"Grain": needs},
                       "trade": {"limits": {"open_offer_units": limit, "offer_slots": 1},
                                 "market_offers": list(offers)}}
        return SurplusGrain().decide(observation, SimpleNamespace(allowed_action_types=allowed))

    def test_retains_two_turns_and_caps_the_standing_offer(self):
        for limit, units in ((800, 70), (40, 40)):
            offer = self.decide(100, 15, limit)["actions"][0]["offers"][0]
            self.assertEqual(offer, dict(resource="Grain", side="sell", units=units, price_per_unit=3))
            self.assertEqual(self.decide(100, 15, limit, [offer]), {"kind": "abstain"})

    def test_withdraws_stale_offer_when_surplus_disappears(self):
        self.assertEqual(self.decide(20, 15, 800, [{"resource": "Grain"}])["actions"],
                         [{"type": "clear_market_offers"}])
        self.assertEqual(self.decide(20, 15, 800), {"kind": "abstain"})
        self.assertEqual(self.decide(100, 15, 800, allowed=()), {"kind": "abstain"})
