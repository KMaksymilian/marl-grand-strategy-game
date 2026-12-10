import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.balancing.parameters import rules_digest
from ml_brain.balancing.runner import Case, Experiment, _EconomyTrail
from ml_brain.balancing.search import _case_matrices, _front
from ml_brain.balancing.tournament import tournament


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios" / "game-balancing"
BRIDGE = ROOT / "target" / "debug" / ("simulation_bridge.exe" if os.name == "nt" else "simulation_bridge")


class BalancingExperimentTests(unittest.TestCase):
    def test_economy_trail_separates_completion_staffing_and_production(self):
        trail = _EconomyTrail({"territory": [{"buildable": True}, {"buildable": False}]})
        position = {"x": 1, "y": 2}
        trail.record_decision(
            [{"type": "construct", "building_type": "bakery", "position": position}],
            [{"index": 0, "outcome": {"status": "applied", "effect": {
                "effect": "project_queued", "project_id": 4,
            }}}], 1,
        )
        building = {"building_id": 1, "building_type": "bakery", "position": position, "current_workers": 0}
        trail.record_turn({"buildings": [building], "last_turn": {
            "completed_projects": [4], "failed_projects": [], "produced": {},
        }}, 3)
        self.assertIsNone(trail.summary()["first_production_turn"])
        self.assertEqual(trail.summary()["staffed_buildings"], {})
        for turn, staff, produced in ((4, 2, {}), (5, 3, {"Bread": 11}), (6, 2, {"Bread": 4})):
            trail.record_turn({"buildings": [{**building, "current_workers": staff}], "last_turn": {
                "completed_projects": [], "failed_projects": [], "produced": produced,
            }}, turn)
        summary = trail.summary()
        self.assertEqual(summary["opening_buildable_tiles"], 1)
        self.assertEqual(summary["construction_projects"]["4"], {
            "building_type": "bakery", "position": position, "queued_turn": 1, "completed_turn": 3,
        })
        self.assertEqual(summary["staffed_buildings"]["1"], {
            "building_type": "bakery", "position": position, "first_staffed_turn": 4, "peak_workers": 3,
        })
        self.assertEqual(summary["first_production_turn"], 5)
        self.assertEqual(summary["first_produced_turn"], {"Bread": 5})
        self.assertEqual(summary["produced"], {"Bread": 15})

    def test_splits_use_distinct_maps_seeds_rosters_and_rotated_seats(self):
        scenarios = [SCENARIOS / f"{name}.toml" for name in ("development", "shortage", "asymmetric", "recovery")]
        search, controls, holdout = _case_matrices(scenarios, 10, 30, [100, 200], [300, 400])
        self.assertEqual(len(search), 8)
        self.assertEqual(len(controls), 24)
        self.assertEqual(len(holdout), 8)
        for field in ("scenario", "seed", "policy_seed", "nation", "settlement"):
            self.assertFalse({getattr(case, field) for case in search} & {getattr(case, field) for case in holdout})
        self.assertEqual({case.rotation for case in search}, {0, 1})
        self.assertEqual({case.rotation for case in holdout}, {0, 1})

    def test_pareto_front_discards_dominated_and_disqualified(self):
        def result(fulfillment, tail, violations=()):
            return {"summary": {"fulfillment": fulfillment, "fulfillment_p10": tail,
                                "population_score": 1, "investment_rate": 0.5},
                    "violations": violations}

        left, right = result(0.9, 0.5), result(0.8, 0.7)
        self.assertCountEqual(
            _front([left, right, result(0.7, 0.6), result(1, 1, ["collapse"])]),
            [left, right],
        )

    @unittest.skipUnless(BRIDGE.is_file(), "build simulation_bridge for the real bridge integration test")
    def test_rotated_runs_are_repeatable_and_resume_without_rewriting(self):
        scenario = SCENARIOS / "development.toml"
        with TemporaryDirectory() as output:
            path = Path(output)
            parallel = Experiment(BRIDGE, path / "parallel", 2)
            serial = Experiment(BRIDGE, path / "serial", 1)
            arguments = (ROOT, [scenario], ["balanced", "passive"], [177], 6)
            expected = tournament(serial, *arguments)
            fresh = tournament(parallel, *arguments)
            self.assertEqual(fresh, expected)
            self.assertEqual(fresh["standings"]["balanced"]["matches"], 2)
            self.assertEqual(fresh["standings"]["balanced"]["mean_closing_territory"], 1)
            self.assertGreater(fresh["standings"]["balanced"]["mean_settlement_fulfillment"], 0)
            self.assertNotEqual(fresh["runs"][0]["assignments"], fresh["runs"][1]["assignments"])
            artifacts = {file: file.stat().st_mtime_ns for file in (parallel.output / "runs").glob("*.json")}
            self.assertEqual(len(artifacts), 2)
            self.assertEqual(tournament(parallel, *arguments)["standings"], fresh["standings"])
            self.assertEqual({file: file.stat().st_mtime_ns for file in artifacts}, artifacts)
            with self.assertRaisesRegex(ValueError, "fixed basket does not match"):
                case = Case(scenario, 178, 6, ("balanced",), ("balanced",))
                parallel.run(ROOT, rules_digest(ROOT), [case], fresh["runs"][:1])
