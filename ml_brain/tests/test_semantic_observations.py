import json
from pathlib import Path
from unittest import TestCase

from ml_brain.policies.encoding.observation import features, quantizable


class ObservationTests(TestCase):
    def test_contract_reset_and_step(self):
        fixture = Path(__file__).parent / "fixtures/brains/turn_contract.json"
        records = json.loads(fixture.read_text(encoding="utf-8"))
        for state in (records[0]["response"]["result"], records[-1]["response"]["result"]["state"]):
            for role in ("nation", "settlement"):
                for obs in state[role + "_observations"].values():
                    for detailed in (False, True):
                        result = features(role, obs, detailed)
                        self.assertEqual(list(result), list(features(role, {}, detailed)))
                        self.assertTrue(all(0 <= v <= 1 for v in result.values()))
                        self.assertEqual(result, features(role, dict(reversed(obs.items())), detailed))
                        self.assertEqual(result, features(role, dict(obs, reward=123, future=999), detailed))

    def test_structure_threshold_and_distance(self):
        def encode(wood, grain, needs):
            stock = {"Wood": wood, "Grain": grain}
            return features("settlement", {"inventory": {"stored": stock}, "needs_per_turn": needs}, False)

        a = encode(200, 0, {"Wood": 200})
        b = encode(199, 1, {"Wood": 200})
        c = encode(0, 200, {"Wood": 200})
        self.assertNotEqual(a, encode(200, 0, {"Grain": 200}))
        self.assertLess(a["short.Wood"], b["short.Wood"])
        self.assertFalse(quantizable("short.Wood"))
        self.assertLess(sum(abs(a[k] - b[k]) for k in a), sum(abs(a[k] - c[k]) for k in a))

    def test_large_nation_distribution_and_anonymity(self):
        towns = [{"settlement_id": i, "gold": i} for i in range(10000)]
        nation = dict(settlements=towns, treasury=2**64 - 1)
        result = features("nation", nation, True)
        self.assertEqual(result["log.treasury"], 1)
        towns.reverse()
        towns[0]["settlement_id"] = 123456
        self.assertEqual(result, features("nation", nation, True))
        towns[0]["gold"] -= 1
        towns[-1]["gold"] += 1
        self.assertNotEqual(result, features("nation", nation, True))

    def test_staffing_and_finance(self):
        for key in ("requested", "employed", "available"):
            self.assertNotEqual(features("settlement", {"workforce": {key: 1}}, False),
                                features("settlement", {}, False))
        self.assertNotEqual(features("settlement", {"gold": 1}, False), features("settlement", {}, False))
        with self.assertRaises(ValueError):
            features("settlement", {"happiness": float("nan")}, False)
