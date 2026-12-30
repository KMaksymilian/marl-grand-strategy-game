"""Hand-computed dual-role metrics and a controlled real-bridge comparison."""

from dataclasses import replace
from pathlib import Path
import json
import unittest
from unittest.mock import patch

from ml_brain import DualRoleEnvironment, EpisodeOrchestrator, StepOutcomeUnknown, TurnRequest
from ml_brain.connection.contracts import (
    NationDecisionResult, SettlementDecisionResult, TurnResponse, _decode_state,
)
from ml_brain.evaluation.comparisons import MetricSelection, PairedExperimentRunner
from ml_brain.evaluation.metrics import METRIC_COLUMNS, TurnEvaluator
from ml_brain.connection.orchestrator import ActorChoice, EpisodeSummary, TurnIntent, TurnRecord

import test_brains_shared_opening as shared_opening


FIXTURE = Path(__file__).parent / "fixtures" / "brains" / "turn_contract.json"
CONFIG = FIXTURE.with_name("paired-evaluation.toml")


def manual_turn():
    """Build a turn fixture with hand-computable conquest, tax, upkeep and trade values."""
    with FIXTURE.open(encoding="utf-8") as file:
        reset, _, step = json.load(file)
    opening = _decode_state(reset["response"]["result"])
    result = step["response"]["result"]
    closing = _decode_state(result["state"])
    first, second = sorted(opening.settlement_observations)
    conquered, winner = 0, 7

    opening.nation_observations[winner] = {
        **opening.nation_observations[conquered], "nation_id": winner, "capital": second,
        "stock": {"Grain": 9}, "settlements": [],
    }
    opening.nation_observations[conquered]["stock"] = {"Wood": 4}
    closing.nation_observations[winner] = closing.nation_observations.pop(conquered)
    new_nation = closing.nation_observations[winner]
    new_nation.update(nation_id=winner, treasury=40, stock={"Grain": 13})
    nation_report = new_nation["last_turn"]
    nation_report["taxes"] = {
        "settlements": {"0": {"nation_id": winner, "production_tax": {"Wood": 2}}},
        "stock_received": {"Wood": 1}, "stock_lost": {"Wood": 1},
    }
    nation_report["decree_upkeep"]["gold_paid"] = 4
    nation_report["military"]["upkeep"].update(
        food_paid=5, gold_paid=2, food_paid_by_material={"Grain": 5},
    )

    for actor_id in (first, second):
        opening.settlement_observations[actor_id]["needs_per_turn"] = {"Wood": 4}
        closing.settlement_observations[actor_id]["nation"]["nation_id"] = winner
    opening.settlement_observations[second]["nation"]["nation_id"] = winner
    first_turn = closing.settlement_observations[first]["last_turn"]
    first_turn.update(
        produced={"Wood": 10}, production_tax={"Wood": 2}, population_consumed={"Wood": 2},
        satisfaction_percent=0.5, market_trades=1, market_trade_units={"Wood": 3},
    )
    second_turn = closing.settlement_observations[second]["last_turn"]
    second_turn.update(
        produced={"Wood": 2, "Grain": 5}, population_consumed={"Wood": 4},
        satisfaction_percent=1.0, trade_received={"Wood": 3},
    )
    return opening, closing, first, second, conquered, winner


class TurnMetricsTest(unittest.TestCase):
    def test_owner_conquest_tax_commands_and_trade_use_their_own_sources(self):
        """Verify that metrics use the appropriate decision, lifecycle, observation and report sources."""
        opening, closing, first, second, conquered, winner = manual_turn()
        request = TurnRequest(0, (), ())
        intent = TurnIntent(opening, (), (
            ActorChoice("nation", conquered, "submitted", elapsed_s=0.4, input_tokens=12, output_tokens=2),
            ActorChoice("nation", winner, "timeout", elapsed_s=0.8),
            ActorChoice("settlement", first, "submitted", elapsed_s=0.2),
            ActorChoice("settlement", second, "abstain", elapsed_s=0.1),
        ), request, b"", elapsed_s=1.6)
        result = TurnResponse(
            closing,
            (NationDecisionResult(conquered, ({
                "index": 0, "kind": "subsidize",
                "outcome": {"status": "applied", "effect": {
                    "effect": "subsidy_delivered", "gold": 3, "delivered": {"Grain": 2}, "returned": {"Grain": 8},
                }},
            },)),),
            (SettlementDecisionResult(first, ({
                "index": 0, "kind": "order_caravan",
                "outcome": {"status": "rejected", "error": {"reason": "insufficient_gold"}},
            },)),),
            {"owner_changes": [{"settlement_id": first, "from_nation_id": conquered, "to_nation_id": winner}],
             "extinct_nation_ids": [conquered]},
        )

        rows = TurnEvaluator().evaluate(intent, result)
        self.assertTrue(all(tuple(row) == METRIC_COLUMNS and row["turn"] == 1 for row in rows))
        values = {(r["scope"], r["actor_id"], r["metric"], r["material"]): r["value"] for r in rows}
        self.assertEqual(len(values), len(rows))
        expected = {
            ("settlement", first, "opening_nation_id", None): conquered,
            ("settlement", first, "nation_id", None): winner,
            ("settlement", first, "owner_changed", None): 1,
            ("settlement", first, "population_change", None): -1,
            ("settlement", first, "fixed_basket_fulfillment", None): 0.5,
            ("settlement", first, "production_tax", "Wood"): 2,
            ("settlement", first, "command_rejection:insufficient_gold", None): 1,
            ("settlement", second, "trade_received", "Wood"): 3,
            ("settlement", second, "commands_submitted", None): 0,
            ("settlement", second, "rejection_rate", None): 0.0,
            ("nation", conquered, "opening_settlement_commands_rejected", None): 1,
            ("nation", conquered, "treasury", None): None,
            ("nation", conquered, "stock", "Wood"): None,
            ("nation", conquered, "present", None): 0,
            ("nation", conquered, "extinct", None): 1,
            ("nation", conquered, "settlements_lost", None): 1,
            ("nation", conquered, "subsidy_gold", None): 3,
            ("nation", conquered, "subsidy_material", "Grain"): 2,
            ("nation", winner, "treasury", None): 40,
            ("nation", winner, "settlements_gained", None): 1,
            ("nation", winner, "production_tax", "Wood"): 2,
            ("nation", winner, "tax_stock_received", "Wood"): 1,
            ("nation", winner, "army_upkeep_food_by_material", "Grain"): 5,
            ("nation", winner, "decree_upkeep_gold", None): 4,
            ("scenario", None, "nations_opening", None): 2,
            ("scenario", None, "nations_closing", None): 1,
            ("scenario", None, "population", None): 177,
            ("scenario", None, "fixed_basket_fulfillment", None): 0.75,
            ("scenario", None, "fixed_basket_size", None): 2,
            ("scenario", None, "market_trades", None): 1,
            ("scenario", None, "market_trade_units", "Wood"): 3,
            ("scenario", None, "produced", "Wood"): 12,
            ("scenario", None, "rejection_rate", None): 0.5,
            ("operations", None, "choice:timeout", None): 1,
            ("operations", None, "decision_seconds_p50", None): 0.2,
            ("operations", None, "decision_seconds_p95", None): 0.8,
            ("operations", None, "input_tokens", None): 12,
            ("operations", None, "turn_seconds", None): 1.6,
        }
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(values[key], value)
        self.assertNotIn(("nation", conquered, "production_tax", "Wood"), values)

    def test_fixed_cohort_counts_disappearing_settlement_and_keeps_empty_demand_missing(self):
        """Verify that the opening cohort includes disappearing settlements and that empty demand yields a missing score."""
        opening, closing, first, second, conquered, winner = manual_turn()
        closing.settlement_observations.pop(second)
        result = TurnResponse(closing, (), (), {"owner_changes": [], "extinct_nation_ids": [conquered]})
        for demand, score in (({"Wood": 4}, 0.25), ({}, None)):
            for observation in opening.settlement_observations.values():
                observation["needs_per_turn"] = demand
            intent = TurnIntent(opening, (), (), TurnRequest(0, (), ()), b"")
            rows = TurnEvaluator().evaluate(intent, result)
            values = {(r["scope"], r["actor_id"], r["metric"]): r["value"] for r in rows if r["material"] is None}
            self.assertEqual(values["scenario", None, "fixed_basket_fulfillment"], score)
            self.assertEqual(values["settlement", second, "present"], 0)
            self.assertIsNone(values["settlement", second, "population"])
            self.assertEqual(values["scenario", None, "commands_submitted"], 0)
            self.assertEqual(values["scenario", None, "rejection_rate"], 0.0)


def run_example(bridge):
    """Run the test matrix and return a small report suitable for JSON export."""
    runner = PairedExperimentRunner.from_toml(CONFIG, revision="8263394")
    abstain = {"kind": "abstain"}

    def run(spec):
        """Run one evaluation arm and inject the fixture interruption when configured."""
        with DualRoleEnvironment(bridge, spec.scenario.path) as env:
            if spec.scenario.scenario_id == "smoke" and spec.scenario_seed == 2028 and spec.variant == "no-subsidy":
                def fail(_request):
                    """Simulate an uncertain step so the interrupted episode contributes no confirmed turn."""
                    raise StepOutcomeUnknown("example interrupted run")
                env.step = fail
            return EpisodeOrchestrator(
                env, spec.assignments, policy_seed=spec.policy_seed, evaluator=TurnEvaluator(),
                nation_agents={
                    "subsidy": shared_opening.ControlledAgent(shared_opening.choose({
                        "type": "subsidize", "settlement_id": 0, "gold": 3, "resources": {},
                    })),
                    "abstain": shared_opening.ControlledAgent(abstain),
                },
                settlement_agents={
                    "caravan": shared_opening.ControlledAgent(shared_opening.choose({
                        "type": "order_caravan", "receiver_id": 1,
                        "offers": [{"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}],
                    })),
                    "abstain": shared_opening.ControlledAgent(abstain),
                },
            ).run_episode(seed=spec.scenario_seed)

    return runner.compare("test", run, (
        MetricSelection("commands_rejected"), MetricSelection("subsidy_gold", "nation", 0),
        MetricSelection("production_tax", "nation", 0, "Wood"),
    ))


class PairedComparisonTest(unittest.TestCase):
    def test_matrix_controls_assignments_and_reports_a_real_pair_and_interruption(self):
        """Verify that the matrix controls assignment changes and reports successful and interrupted pairs."""
        runner = PairedExperimentRunner.from_toml(CONFIG, revision="8263394")
        self.assertEqual({a.scenario_seed for a, _ in runner.plan("validation")}, {2026})
        for a, b in runner.plan("test"):
            self.assertEqual(a.scenario, b.scenario)
            self.assertEqual(a.scenario_seed, b.scenario_seed)
            self.assertEqual(a.policy_seed, b.policy_seed)
            self.assertEqual(a.assignments.settlement, b.assignments.settlement)
            self.assertEqual(a.assignments.defaults, b.assignments.defaults)
            self.assertEqual(
                {actor for actor in a.assignments.nation if a.assignments.nation[actor] != b.assignments.nation[actor]},
                {0},
            )
        shared_opening.SharedOpeningIntegrationTest.setUpClass()
        report = run_example(shared_opening.SharedOpeningIntegrationTest.bridge)
        self.assertEqual((report["expected_pairs"], report["complete_pairs"], report["excluded_pairs"]), (4, 3, 1))
        complete, incomplete, control_a, control_b = report["pairs"]
        self.assertEqual([row["delta"] for row in complete["metrics"]], [-1, 3, 0])
        self.assertEqual(incomplete["runs"][1]["reason"], "step_unknown")
        self.assertEqual(incomplete["metrics"], [])
        self.assertTrue(control_a["complete"] and control_b["complete"])
        smoke_report = report["scenarios"][0]
        self.assertEqual(smoke_report["complete_pair_fraction"], 0.5)
        self.assertEqual(smoke_report["metrics"][0]["mean_delta"], -1)
        self.assertEqual(smoke_report["metrics"][2]["missing_metric_pairs"], 0)
        json.dumps(report, allow_nan=False)

    def test_sparse_trade_is_zero_but_absent_actors_and_explicit_nulls_stay_missing(self):
        """Verify that sparse trade is zero only for observed actors with no explicit missing value."""
        runner = PairedExperimentRunner.from_toml(CONFIG, revision="8263394")
        runner = replace(runner, scenarios=runner.scenarios[:1])

        def run(spec):
            """Return the synthetic rows for one arm of the sparse-trade comparison."""
            opening, closing, first, _, conquered, _ = manual_turn()
            alternative = spec.variant == runner.alternative_id
            if alternative:
                report = closing.settlement_observations[first]["last_turn"]
                report.update(market_trades=0, market_trade_units={})
            intent = TurnIntent(
                opening, spec.assignments.resolve(opening, spec.policy_seed), (), TurnRequest(0, (), ()), b"",
            )
            result = TurnResponse(closing, (), (), {"owner_changes": [], "extinct_nation_ids": [conquered]})
            rows = TurnEvaluator().evaluate(intent, result)
            if alternative:
                for row in rows:
                    if (row["scope"], row["metric"], row["material"]) == ("scenario", "produced", "Wood"):
                        row["value"] = None
            return EpisodeSummary(closing, (TurnRecord(intent, result, metrics=tuple(rows)),))

        comparison = runner.compare("validation", run, (
            MetricSelection("market_trade_units", material="Wood"),
            MetricSelection("produced", material="Wood"),
            MetricSelection("stock", "nation", 0, "Grain"),
        ))
        metrics = comparison["pairs"][0]["metrics"]
        self.assertEqual((metrics[0]["baseline"], metrics[0]["alternative"], metrics[0]["delta"]), (3, 0, 3))
        self.assertEqual((metrics[1]["baseline"], metrics[1]["alternative"], metrics[1]["delta"]), (12, None, None))
        self.assertIsNone(metrics[2]["baseline"])
        self.assertEqual([row["sample_pairs"] for row in comparison["scenarios"][0]["metrics"]], [1, 0, 0])

    def test_bridge_startup_and_reset_errors_exclude_only_the_affected_pair(self):
        """Verify that bridge startup and reset failures exclude their pair while the matrix continues."""
        shared_opening.SharedOpeningIntegrationTest.setUpClass()
        bridge = shared_opening.SharedOpeningIntegrationTest.bridge
        runner = PairedExperimentRunner.from_toml(CONFIG, revision="8263394")

        def run(spec):
            """Raise or return the fixture result for the specified evaluation arm."""
            if spec.scenario.scenario_id == "smoke":
                if spec.variant == runner.baseline_id:
                    DualRoleEnvironment(bridge.with_name("missing-simulation-bridge.exe"), spec.scenario.path)
                with DualRoleEnvironment(bridge, spec.scenario.path) as env:
                    with patch.object(env, "_exchange", side_effect=EOFError("bridge reset lost")):
                        env.reset(spec.scenario_seed)
                self.fail("the bridge should have raised")
            with DualRoleEnvironment(bridge, spec.scenario.path) as env:
                abstain = shared_opening.ControlledAgent({"kind": "abstain"})
                return EpisodeOrchestrator(
                    env, spec.assignments, policy_seed=spec.policy_seed, evaluator=TurnEvaluator(),
                    nation_agents={"subsidy": abstain, "abstain": abstain},
                    settlement_agents={"caravan": abstain, "abstain": abstain},
                ).run_episode(spec.scenario_seed)

        comparison = runner.compare("validation", run, (MetricSelection("population"),))
        excluded, complete = comparison["pairs"]
        self.assertTrue(complete["complete"])
        self.assertEqual(comparison["excluded_pairs"], 1)
        self.assertEqual([entry["reason"] for entry in excluded["runs"]], ["bridge_startup", "bridge_error"])
        self.assertEqual([entry["bridge_failures"] for entry in excluded["runs"]], [1, 1])

        def disk_error(_spec):
            """Simulate an unrelated disk error escaping from the evaluation runner."""
            raise FileNotFoundError("comparison artifact")

        with self.assertRaisesRegex(FileNotFoundError, "comparison artifact"):
            runner.compare("validation", disk_error, (MetricSelection("population"),))

    def test_rejects_seed_leakage_and_unchanged_assignment(self):
        """Verify that the matrix rejects reused scenario seeds and comparisons with identical assignments."""
        runner = PairedExperimentRunner.from_toml(CONFIG, revision="8263394")
        with self.assertRaisesRegex(ValueError, "disjoint"):
            replace(runner, validation_seeds=runner.test_seeds)
        with self.assertRaisesRegex(ValueError, "change one"):
            replace(runner, changed_agent="subsidy")


if __name__ == "__main__":
    unittest.main()
