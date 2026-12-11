"""Verify strategy controls and competence through real dual-role turns."""

import os
from pathlib import Path
from statistics import mean
import unittest
from unittest.mock import patch

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.balancing.policies import PROFILES, Investment, _best_site, make_agents
from ml_brain.balancing.runner import _capital_positions
from ml_brain.contracts import DecisionContext
from ml_brain.policies.codec import DecisionCodec


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios" / "game-balancing"


class BalancingProfileTest(unittest.TestCase):
    def test_role_registries_and_configurable_budgets(self):
        nations, settlements = make_agents(overrides={"defense": {"reserve_turns": 7, "tax_rate": 0.03}})
        self.assertEqual(tuple(nations), PROFILES)
        self.assertEqual(tuple(settlements), PROFILES)
        self.assertEqual(nations["defense"].profile.tax_rate, 0.03)
        self.assertEqual(settlements["defense"].profile.reserve_turns, 7)
        with self.assertRaises(ValueError):
            make_agents(overrides={"balanced": {"reserve_turns": 0}})

    def test_exact_commute_overrides_estimates_only_for_production(self):
        near = {"position": {"x": 1, "y": 19}}
        far = {"position": {"x": 2, "y": 19}}
        estimates = {(1, 19): (0.2, 20), (2, 19): (1.0, 10)}
        production = {"recipes": [{}]}
        passive = {"recipes": []}

        self.assertEqual(_best_site([near, far], production, set(), estimates), (far, 1.0))
        near["commute_multiplier"] = 0.75
        far["commute_multiplier"] = 0.0
        self.assertEqual(_best_site([near, far], production, set(), estimates), (near, 0.75))
        self.assertIsNone(_best_site([far], production, set(), estimates))
        self.assertEqual(_best_site([near, far], passive, set(), estimates), (near, 1.0))
        self.assertEqual(_best_site([near], production, set(), {}), (near, 0.75))

    def test_staffing_duplicate_producers_preserves_valid_settlement_decision(self):
        _, settlements = make_agents()
        agent = settlements["balanced"]
        actions = ("set_storage_order", "set_building_workers")
        context = DecisionContext(92, 0, "settlement", actions, 0, 100.0)
        codec = DecisionCodec()
        order = {"type": "set_storage_order", "order": ["Clay", "Wood"]}
        for need, clay_stock, workforce, first_capacity, first, second in (
            (3, 9, 4, 10, 1, 0),  # The first worker oversupplies the remaining demand.
            (750, 2_250, 4, 1, 1, 1),  # The second producer staffs only for residual demand.
            (500, 9, 3, 2, 2, 1),  # The two producers hit the building and settlement caps.
        ):
            with self.subTest(need=need, workforce=workforce):
                buildings = [
                    {
                        "building_id": building_id,
                        "building_type": "clay_pit",
                        "position": {"x": building_id, "y": 0},
                        "active": True,
                        "location_productivity": productivity,
                        "max_workers": capacity,
                        "requested_workers": requested,
                        "selected_recipe_id": "default",
                    }
                    for building_id, capacity, requested, productivity in (
                        (1, first_capacity, 0, 0.8), (2, 10, 2, 0.4),
                    )
                ]
                observation = {
                    "needs_per_turn": {"Clay": need},
                    "inventory": {
                        "stored": {"Clay": clay_stock},
                        "capacity": 4_000,
                        "stored_total": clay_stock,
                        "storage_order": ["Wood", "Clay"],
                    },
                    "building_types": [{
                        "building_type": "clay_pit",
                        "recipes": [{"id": "default", "inputs": {}, "outputs": {"Clay": 1_000}}],
                    }],
                    "buildings": buildings,
                    "territory": [],
                    "workforce": {"available": workforce},
                    "nation": {"tax_rate": 0.1},
                    "last_turn": None,
                    "projects": [],
                    "next_project_id": None,
                    "trade_partners": [],
                }

                decision = codec.validate(agent.decide(observation, context), "settlement", actions)

                self.assertEqual(decision["actions"], [
                    order,
                    {"type": "set_building_workers", "building_id": 2, "workers": second},
                    {"type": "set_building_workers", "building_id": 1, "workers": first},
                ])

    def test_stale_sale_refresh_preserves_scheduled_plantation(self):
        _, settlements = make_agents()
        agent = settlements["balanced"]
        allowed = ("set_storage_order", "set_building_workers", "construct", "publish_market_offers")
        context = DecisionContext(21, 0, "settlement", allowed, 0, 100.0)
        observation = {
            "turn": 21,
            "needs_per_turn": {"Grain": 7_500, "Wood": 2_000},
            "inventory": {
                "stored": {"Grain": 6_526, "Wood": 26_666},
                "stored_total": 33_192,
                "capacity": 130_000,
            },
            "building_types": [],
            "buildings": [],
            "projects": [],
            "gold": 0,
            "trade_partners": [{"settlement_id": 1, "trade_allowed": True}],
            "trade": {
                "market_offers": [
                    {"resource": "Grain", "side": "sell", "units": 5_626, "price_per_unit": 2},
                ],
                "known_markets": [],
                "caravans_in_transit": 0,
                "caravans_returning": 0,
            },
        }
        plantation = {"type": "construct", "building_type": "plantation", "position": {"x": 27, "y": 20}}
        investment = Investment(plantation, {"Wood": 20_000}, 1, False, True)
        release = {"type": "set_building_workers", "building_id": 0, "workers": 0}
        assign = {"type": "set_building_workers", "building_id": 2, "workers": 25}
        discretionary = {"type": "set_building_workers", "building_id": 3, "workers": 1}
        refresh = {
            "type": "publish_market_offers",
            "offers": [{"resource": "Wood", "side": "sell", "units": 666, "price_per_unit": 2}],
        }
        for storage_order, staffing in (
            (["Wood", "Grain"], [release, assign]),
            (["Grain", "Wood"], [release, assign, discretionary]),
        ):
            with self.subTest(storage_order=storage_order):
                observation["inventory"]["storage_order"] = storage_order
                with patch.object(type(agent), "staffing", return_value=staffing), patch.object(
                    type(agent), "investment", return_value=investment,
                ):
                    decision = DecisionCodec().validate(agent.decide(observation, context), "settlement", allowed)
                self.assertEqual(decision["actions"], [release, assign, plantation, refresh])


class BalancingStrategyIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("SIMULATION_BRIDGE")
        if configured:
            cls.bridge = Path(configured).resolve(strict=True)
        else:
            executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
            target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
            cls.bridge = target / "debug" / executable
            if not cls.bridge.is_file():
                raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")
    def run_profiles(self, scenario, first, second, *, turns=30, seed=2026, legacy_tiles=False):
        assignments = AssignmentPolicy(nation={0: first, 1: second}, settlement={0: first, 1: second})
        path = SCENARIOS / f"{scenario}.toml"
        with DualRoleEnvironment(self.bridge, path) as environment:
            opening = environment.reset(seed)
            capitals = _capital_positions(path, opening.settlement_observations)
            nations, settlements = make_agents(capital_positions=capitals)
            runner = EpisodeOrchestrator(
                environment, assignments, nation_agents=nations, settlement_agents=settlements,
            )
            for nation in opening.nation_observations.values():
                for foreign in nation["foreign_settlements"]:
                    self.assertNotEqual(foreign["nation_id"], nation["nation_id"])
                    self.assertEqual(set(foreign), {"nation_id", "province_id", "settlement_id"})
            records = []
            for _ in range(turns):
                if legacy_tiles:
                    for observation in opening.settlement_observations.values():
                        for tile in observation["territory"]:
                            tile.pop("commute_multiplier", None)
                turn = runner.run_turn(opening)
                self.assertIsNotNone(turn.result, turn.failure)
                self.assertFalse(any(choice.status not in {"submitted", "abstain"} for choice in turn.intent.choices))
                opening = turn.result.state
                records.append(turn)
        return records

    def test_generated_settlements_staff_starters_and_save_for_own_construction(self):
        records = self.run_profiles("generated", "balanced", "trade", turns=18, seed=401)

        def produced(actor, material):
            return sum(
                record.result.state.settlement_observations[actor]["last_turn"]["produced"].get(material, 0)
                for record in records
            )

        self.assertGreater(produced(0, "Wood"), 0)
        self.assertGreater(produced(1, "Wood"), 0)
        self.assertGreater(produced(1, "Limestone"), 0)
        for observation in records[-1].result.state.settlement_observations.values():
            for building in observation["buildings"]:
                self.assertGreater(building["location_productivity"], 0)

    def test_expansion_after_bad_commute_can_support_a_bakery(self):
        records = self.run_profiles("generated", "trade", "balanced", turns=80, seed=1504, legacy_tiles=True)
        settlements = records[-1].result.state.settlement_observations
        failures = [
            building
            for building in settlements[1]["buildings"]
            if building["location_productivity"] == 0
        ]
        self.assertGreater(len(failures), 0)
        self.assertLessEqual(len(failures), 3)
        self.assertTrue(all(building["current_workers"] == 0 for building in failures))
        self.assertGreaterEqual(
            sum(building["building_type"] == "plantation" and building["current_workers"] > 0
                for building in settlements[1]["buildings"]),
            2,
        )
        reports = [record.result.state.settlement_observations[0]["last_turn"] for record in records[-30:]]
        self.assertGreaterEqual(sum(report["produced"].get("Grain", 0) > 0 for report in reports), 20)
        bread_turns = [report["produced"].get("Bread", 0) > 0 for report in reports]
        self.assertGreaterEqual(sum(bread_turns), 20)
        self.assertTrue(all(first or second for first, second in zip(bread_turns, bread_turns[1:])))
        self.assertTrue(all(report["production_consumed"].get("Grain", 0) > 0
                            for report, bread in zip(reports, bread_turns, strict=True) if bread))

    def test_essential_stock_budget_beats_controls_in_shortage(self):
        def needs(records):
            return mean(
                settlement["last_turn"]["satisfaction_percent"]
                for record in records for settlement in record.result.state.settlement_observations.values()
            )

        active = self.run_profiles("shortage", "economy", "trade")
        passive = self.run_profiles("shortage", "passive", "passive")
        random = self.run_profiles("shortage", "random", "random")
        repeated = self.run_profiles("shortage", "random", "random")
        self.assertGreater(needs(active), needs(passive))
        self.assertGreater(needs(active), needs(random))
        self.assertEqual([r.intent.request_bytes for r in random], [r.intent.request_bytes for r in repeated])

    def test_military_recruits_and_reaches_the_opposing_province(self):
        for profiles in (("military", "defense"), ("defense", "military")):
            with self.subTest(profiles=profiles):
                records = self.run_profiles("asymmetric", *profiles)
                operations = {
                    action["kind"]
                    for record in records for decision in record.result.nation_decisions for action in decision.results
                    if action["outcome"]["status"] == "applied"
                }
                self.assertTrue({"recruit_units", "declare_war", "move_army"} <= operations)
                self.assertTrue(any(record.result.lifecycle["owner_changes"] for record in records))
