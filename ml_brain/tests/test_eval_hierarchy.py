import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.scripts.eval_hierarchy import design, run


class HierarchyRunnerTests(unittest.TestCase):
    def test_paired_reference_seeds_and_sealed_map_rejection(self):
        local, left = design("local", "reference100", 1001, 1, None, None)
        hrl, right = design("hrl", "reference100", 1001, 1, None, None)
        self.assertEqual(local, hrl)
        self.assertEqual(local.train_maps, (2114, 2118))
        for design_row in (left, right):
            self.assertEqual(design_row["validation"]["seed"], 2119)
            self.assertEqual(design_row["world_seed"], 15823185554609744358)
            self.assertEqual(design_row["policy_seed"], 5002724569312553779)
        for profile, terrain in (("reference100", 3001), ("thesis500", 3017),
                                 ("reference100", 2114), ("thesis500", 2119)):
            with self.assertRaisesRegex(ValueError, "open validation"):
                design("hrl", profile, 1001, 1, terrain, None)

    @unittest.skipUnless(os.environ.get("EVAL_BRIDGE"), "set EVAL_BRIDGE to the release bridge")
    def test_one_step_both_methods_and_exports(self):
        with TemporaryDirectory() as tmp:
            for method, games in (("local", 2), ("hrl", 6)):
                out = Path(tmp) / method
                rows = run(os.environ["EVAL_BRIDGE"], out, method=method, cutoff=1)
                self.assertEqual(len(rows), games)
                self.assertEqual({r["turns"] for r in rows}, {1})
                self.assertEqual({r["map_seed"] for r in rows[1:]}, {2119})
                manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
                with (out / "results.csv").open(newline="", encoding="utf-8") as f:
                    records = list(csv.DictReader(f))
                self.assertEqual(len(records), games)
                self.assertEqual({r["run_id"] for r in records}, {manifest["run_id"]})
                for key in ("checkpoint_sha256", "revision", "software", "hardware"):
                    self.assertTrue(manifest[key])
                with self.assertRaises(FileExistsError):
                    run(os.environ["EVAL_BRIDGE"], out, method=method, cutoff=1)
