"""Replay shared CUDA checkpoints across a real interpreter restart."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import torch

from ml_brain.tests.test_online_runner import BRIDGE
from ml_brain.training.shared_marl import DEFAULT_SOURCE, SCENARIOS


@unittest.skipUnless(torch.cuda.is_available() and DEFAULT_SOURCE.is_file()
                     and (SCENARIOS / "train-5.toml").is_file()
                     and Path(os.environ.get("SIMULATION_BRIDGE", BRIDGE)).is_file(),
                     "requires CUDA, compact source, continental variants and bridge")
class SharedMarlRecovery(unittest.TestCase):
    def test_episode_boundary_matches_continuous(self):
        with TemporaryDirectory() as tmp:
            fresh, resumed = (Path(tmp) / s for s in ("fresh", "resumed"))
            for root, until in ((fresh, 2), (resumed, 1), (resumed, 2)):
                subprocess.run([sys.executable, "-m", "ml_brain.scripts.batch", "marl", str(root),
                                "--ids", "1,0", "--turns", "2", "--episodes", str(until)],
                               check=True, stdout=subprocess.DEVNULL)
            for n in (1, 2):
                left, right = (p / f"cp-{n}" for p in (fresh, resumed))
                for name in ("model.json", "trace.jsonl"):
                    self.assertEqual((left / name).read_bytes(), (right / name).read_bytes())
                a, b = (json.loads((p / "metrics.json").read_text()) for p in (left, right))
                self.assertEqual(a["model"], b["model"])
                self.assertEqual(a["per_actor"], b["per_actor"])
                self.assertTrue(all(v["updates"] > 0 for v in a["per_actor"].values()))
