"""V3 storage and construction projections, offline."""

import os
from pathlib import Path
import unittest

from ml_brain import DualRoleEnvironment
from ml_brain.connection.contracts import SettlementDecision, TurnRequest
from ml_brain.policies.profiles import STORAGE_DESCRIPTIONS, rank_sites, storage_orders


class StorageTests(unittest.TestCase):
    def test_orders_are_distinct_and_use_only_observed_catalog(self):
        catalog = ("Wood", "Grain", "Bread", "Salt", "Stone", "Tools", "FortificationComponents")
        obs = {
            "inventory": {"stored": {"Bread": 90, "Wood": 3}},
            "needs_per_turn": {"Bread": 100, "Wood": 50},
            "projects": [{"remaining_resources": {"Stone": 20}}],
            "buildings": [{"building_type": "mill", "active": True, "selected_recipe_id": "salted"}],
            "building_types": [{
                "building_type": "mill", "construction_resources": {"Tools": 1},
                "recipes": [{"id": "plain", "inputs": {"Grain": 150}},
                            {"id": "salted", "inputs": {"Salt": 2}}],
            }],
        }
        orders = storage_orders(obs, (*catalog, "Labour", "Salt"))
        self.assertEqual(list(orders), list(STORAGE_DESCRIPTIONS))
        self.assertEqual(len(set(orders.values())), 8)
        self.assertEqual(orders, storage_orders(obs, catalog))
        for order in orders.values():
            self.assertCountEqual(order, catalog)
        self.assertEqual(orders["default"], catalog)
        self.assertEqual(orders["food_first"][:2], ("Grain", "Bread"))
        self.assertEqual(orders["population_first"][:2], ("Bread", "Wood"))
        self.assertEqual(orders["construction_first"][:2], ("Stone", "Tools"))
        self.assertEqual(orders["industry_first"][:2], ("Salt", "Grain"))
        self.assertEqual(orders["military_first"][:2], ("FortificationComponents", "Tools"))
        self.assertEqual(orders["scarcity_first"][:3], ("Wood", "Stone", "Bread"))
        self.assertEqual(orders["balanced"][:3], ("Bread", "Stone", "Salt"))
        obs["inventory"]["stored"]["Wood"] = 100
        self.assertEqual(storage_orders(obs, catalog)["scarcity_first"][0], "Stone")
        self.assertEqual(orders["scarcity_first"][0], "Wood")

    def test_catalog_changes_and_empty_orders(self):
        for catalog in ((), ("Tin",), ("Tin", "Wool", "Copper")):
            orders = storage_orders({"needs_per_turn": {"Grain": 20}}, catalog)
            self.assertEqual(set(orders.values()), {catalog})

    def test_real_v3_storage_order_persists_without_reissuing(self):
        root = Path(__file__).resolve().parents[2]
        target = Path(os.environ.get("CARGO_TARGET_DIR", root / "target"))
        executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        bridge = Path(os.environ.get("SIMULATION_BRIDGE", target / "debug" / executable))
        if not bridge.is_file():
            self.skipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
        with DualRoleEnvironment(bridge, root / "scenarios/ml-brains-evaluation.toml", command_limit=5) as env:
            state = env.reset(2026)
            resources = state.decision_contract.settlements[0]["actions"]["set_storage_order"][0][0]["values"]
            obs = state.settlement_observations[0]
            priorities = storage_orders(obs, resources)
            self.assertEqual(list(priorities["default"]), obs["inventory"]["storage_order"])
            order = list(priorities["population_first"])
            self.assertNotEqual(order, obs["inventory"]["storage_order"])
            command = SettlementDecision(0, [{"type": "set_storage_order", "order": order}])
            response = env.step(TurnRequest(state.turn, [], [command]))
            self.assertEqual(response.settlement_decisions[0].results[0]["outcome"]["status"], "applied")
            self.assertEqual(response.state.settlement_observations[0]["inventory"]["storage_order"], order)
            following = env.step(TurnRequest(response.state.turn, [], []))
            self.assertEqual(following.state.settlement_observations[0]["inventory"]["storage_order"], order)


class RankingTests(unittest.TestCase):
    def test_legal_sites_ranked_by_selected_building_then_site_id(self):
        obs = {
            "building_types": [
                {"building_type": "plantation", "biome_efficiencies": {"forest": 75, "grassland": 100}},
                {"building_type": "logging_camp", "biome_efficiencies": {"forest": 100, "taiga": 100}},
                {"building_type": "warehouse"},
            ],
            "territory": [
                {"elevation": "lowland", "moisture": "humid"},
                {"elevation": "plains", "moisture": "normal"},
                {"elevation": "plains", "moisture": "wet"},
                {"elevation": "highland", "moisture": "wet"},
            ],
        }
        self.assertEqual(rank_sites(obs, "plantation", (2, 1, 0), 2), (1, 0))
        self.assertEqual(rank_sites(obs, "plantation", (2, 0), 1), (0,))
        self.assertEqual(rank_sites(obs, "logging_camp", (3, 2), 8), (2, 3))
        self.assertEqual(rank_sites(obs, "warehouse", (3, 1), 1), (1,))
        self.assertEqual(rank_sites(obs, "plantation", (2, 1, 0), None), (2, 1, 0))
        self.assertEqual(rank_sites(obs, "warehouse", (3,), 8), (3,))
        self.assertEqual(rank_sites(obs, "warehouse", (), 8), ())

    def test_48_sites_keep_eight_real_ids(self):
        obs = {
            "building_types": [{"building_type": "quarry", "biome_efficiencies": {"hills": 75, "snow": 100}}],
            "territory": [{"elevation": "highland", "moisture": "dry"}] * 38
                         + [{"elevation": "mountain", "moisture": "wet"}] * 10,
        }
        self.assertEqual(rank_sites(obs, "quarry", range(48), 8), tuple(range(38, 46)))
