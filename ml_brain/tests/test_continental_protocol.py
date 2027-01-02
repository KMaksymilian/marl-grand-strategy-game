import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest

from ml_brain.scripts.continental_protocol import MANIFEST, materialize


class ContinentalProtocolTest(unittest.TestCase):
    def test_manifest_changes_only_target_profile_and_designated_placements(self):
        manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
        base = tomllib.loads(Path(manifest["base"]).read_text(encoding="utf8"))
        with TemporaryDirectory() as folder:
            records = materialize(Path(folder))
            self.assertEqual(len(records), len({r["world"] for r in records}))
            self.assertEqual(records, materialize(Path(folder)))
            locations = {"train": set(), "validation": set(), "test": set()}
            for record in records:
                spec = manifest["variants"][record["name"]]
                with self.subTest(name=record["name"]):
                    variant = tomllib.loads(Path(record["scenario"]).read_text(encoding="utf8"))
                    self.assertEqual(variant["map"], base["map"])
                    self.assertEqual(variant["turn_limit"], 100)
                    self.assertEqual(len(variant["settlements"]), 20)
                    for i, settlement in enumerate(variant["settlements"]):
                        location = spec["swap_with"] if i == 0 else (0 if i == spec["swap_with"] else i)
                        expected = base["settlements"][location]
                        self.assertEqual((settlement["province"], settlement["capital"]),
                                         (expected["province"], expected["capital"]))
                        self.assertEqual(settlement.get("join_nation_of_settlement"),
                                         base["settlements"][i].get("join_nation_of_settlement"))
                        self.assertEqual("start" in settlement, i == 0)
                    target = variant["settlements"][0]
                    self.assertEqual(target["start"]["population"], spec["population"])
                    self.assertEqual(target["start"]["materials"]["wood"], spec["wood"])
                    locations[record["split"]].add(target["province"])
            self.assertGreaterEqual(len(locations["test"]), 3)
            self.assertTrue(locations["test"].isdisjoint(locations["train"] | locations["validation"]))
