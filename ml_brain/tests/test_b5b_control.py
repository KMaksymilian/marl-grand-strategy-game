import os
from pathlib import Path
import unittest

from ml_brain.scripts.b5b_control import control


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class ControlTest(unittest.TestCase):
    def test_projected_sale_preserves_packet_and_trade(self):
        projected, rows = control("manual", 0, 6)
        raw, before = control("manual", 0, 6, projected=False)
        self.assertEqual(raw, projected)
        self.assertEqual(before, rows)
        self.assertTrue(all(row["results"][0]["outcome"]["status"] == "applied" for row in rows))
        self.assertEqual(rows[0]["actions"][0]["offers"][0]["resource"], "Grain")
        self.assertEqual(rows[0]["last"]["market_trades"], 0)
        self.assertGreater(sum(row["last"]["market_trades"] for row in rows), 0)
        stop, _ = control("stop", 0, 6)
        self.assertEqual(stop["commands"], 0)
        self.assertGreater(projected["welfare"], stop["welfare"])
        self.assertEqual(projected["final"]["happiness"], stop["final"]["happiness"])

    def test_repeatable_legal_random(self):
        self.assertEqual(control("random", 1, 3), control("random", 1, 3))
