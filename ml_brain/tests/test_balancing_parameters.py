"""Verify the balancing inventory and isolated TOML snapshots."""

import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path

from ml_brain import DualRoleEnvironment
from ml_brain.balancing.parameters import (
    inventory,
    inventory_payload,
    materialize_rules,
    materialize_scenario,
    rules_digest,
    scenario_inventory,
)


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-evaluation.toml"


def load(path):
    with path.open("rb") as source:
        return tomllib.load(source)


def leaf_count(value):
    if isinstance(value, dict) and value:
        return sum(map(leaf_count, value.values()))
    if isinstance(value, list) and value:
        return sum(map(leaf_count, value))
    return 1


class BalancingParameterTest(unittest.TestCase):
    def test_inventory_covers_all_rule_leaves_and_explains_exclusions(self):
        parameters = inventory(ROOT)
        files = {item.file for item in parameters}
        self.assertEqual(len(files), 10)
        self.assertEqual(len(parameters), sum(leaf_count(load(ROOT / file)) for file in files))
        self.assertEqual(len({item.key for item in parameters}), len(parameters))
        self.assertEqual(len(json.loads(json.dumps(inventory_payload(parameters)))), len(parameters))
        for item in parameters:
            with self.subTest(key=item.key):
                if item.bounds is None:
                    self.assertTrue(item.exclusion)
                else:
                    self.assertIsNone(item.exclusion)
                    self.assertLessEqual(item.bounds[0], item.value)
                    self.assertGreaterEqual(item.bounds[1], item.value)
                if item.file == "settlement_needs.toml" and "inventory_units_per_resident_per_turn" in item.path:
                    self.assertGreater(item.bounds[0], 0)
        for file in ("deposit_colors.toml", "settlement_start.toml"):
            self.assertTrue(all(item.bounds is None for item in parameters if item.file == file))

    def test_snapshot_changes_only_selected_rules_and_refuses_to_overwrite(self):
        parameter = next(
            item for item in inventory(ROOT)
            if item.file == "settlement_needs.toml"
            and item.path == ("tiers", 1, "inventory_units_per_resident_per_turn", "grain")
        )
        original_digest = rules_digest(ROOT)
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "rules"
            copied = materialize_rules(ROOT, destination, {parameter.key: 65})
            self.assertNotEqual(rules_digest(copied), original_digest)
            old = load(ROOT / parameter.file)
            old["tiers"][1]["inventory_units_per_resident_per_turn"]["grain"] = 65
            self.assertEqual(load(copied / parameter.file), old)
            self.assertEqual((copied / "buildings.toml").read_bytes(), (ROOT / "buildings.toml").read_bytes())
            with self.assertRaises(FileExistsError):
                materialize_rules(ROOT, destination, {})
        self.assertEqual(rules_digest(ROOT), original_digest)

    def test_invalid_or_degenerate_overrides_do_not_publish_a_snapshot(self):
        parameters = inventory(ROOT)
        minimum = next(item for item in parameters if item.file == "units.toml" and item.path == ("rules", "max_morale"))
        food = next(item for item in parameters if item.file == "units.toml" and item.path == ("units", 0, "food_upkeep"))
        label = next(item for item in parameters if item.file == "units.toml" and item.path == ("units", 0, "name"))
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "invalid"
            for overrides in ({minimum.key: 90}, {food.key: 0}, {food.key: True}, {label.key: 1}, {"unknown": 1}):
                with self.subTest(overrides=overrides):
                    with self.assertRaises(ValueError):
                        materialize_rules(ROOT, destination, overrides)
                    self.assertFalse(destination.exists())

    def test_scenario_snapshot_round_trips_and_loads_every_rule_in_rust(self):
        configured = os.environ.get("SIMULATION_BRIDGE")
        executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        bridge = Path(configured).resolve(strict=True) if configured else target / "debug" / executable
        if not bridge.is_file():
            self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        population = next(
            item for item in scenario_inventory(SCENARIO)
            if item.path == ("settlements", 0, "start", "population")
        )
        overrides = {}
        files = set()
        for item in inventory(ROOT):
            if item.bounds and item.file not in files and item.path[-1] != "initial_morale":
                lower, upper = item.bounds
                overrides[item.key] = lower if lower != item.value else upper
                files.add(item.file)
        self.assertEqual(len(files), 8)
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp)
            rules = materialize_rules(ROOT, destination / "rules", overrides)
            scenario = materialize_scenario(
                SCENARIO, destination / "variant.toml", rules, {population.key: 70}, turn_limit=19,
            )
            expected = load(SCENARIO)
            expected["rules_directory"] = rules.resolve().as_posix()
            expected["turn_limit"] = 19
            expected["settlements"][0]["start"]["population"] = 70
            self.assertEqual(load(scenario), expected)
            with self.assertRaises(FileExistsError):
                materialize_scenario(SCENARIO, scenario, rules)
            with DualRoleEnvironment(bridge, scenario) as environment:
                state = environment.reset(seed=2026)
                self.assertEqual(state.turn, 0)


if __name__ == "__main__":
    unittest.main()
