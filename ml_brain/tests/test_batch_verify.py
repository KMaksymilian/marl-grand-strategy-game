import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.scripts.batch_verify import verify


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class BatchProcessTest(unittest.TestCase):
    def test_restart_and_isolated_evaluation(self):
        with TemporaryDirectory() as root:
            result = verify(Path(root) / "runs", episodes=2, turns=2)
            self.assertEqual(result["resume"], result["eval_isolation"])
