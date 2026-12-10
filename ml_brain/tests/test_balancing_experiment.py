import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.balancing.parameters import rules_digest
from ml_brain.balancing.runner import Case, Experiment
from ml_brain.balancing.search import _case_matrices, _front
from ml_brain.balancing.tournament import tournament


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios" / "game-balancing"
BRIDGE = ROOT / "target" / "debug" / ("simulation_bridge.exe" if os.name == "nt" else "simulation_bridge")


class BalancingExperimentTests(unittest.TestCase):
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
