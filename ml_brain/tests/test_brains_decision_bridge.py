"""Exercise the shared decision slice through the real Rust process."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain import AssignmentPolicy, DualRoleEnvironment, EpisodeOrchestrator
from ml_brain.backends.base import ModelReply
from ml_brain.contracts import NationDecision, SettlementDecision, TurnRequest
from ml_brain.environment import StepRejected
from ml_brain.episodes.journal import EpisodeJournal
from ml_brain.episodes.replay import EpisodeReplay
from ml_brain.policies.agents import NationModelAgent, SettlementModelAgent
from ml_brain.policies.rl import RLAgent


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios" / "ml-brains-smoke.toml"
ASSIGNMENTS = AssignmentPolicy(nation={0: "nation"}, settlement={1: "settlement"})
STOP = {"type": "stop"}


def subsidy(settlement_id, gold):
    return {"type": "subsidize", "settlement_id": settlement_id, "gold": gold}


def plantation(site):
    return {"type": "construct", "building_type": "plantation", "site": site}


class ScriptedText:
    def __init__(self, selections):
        self.reply = ModelReply(json.dumps({"kind": "selections", "selections": selections}))

    def generate(self, request, deadline):
        return self.reply


def numeric_agent(selections):
    values = iter(value for selection in selections for value in selection.values())

    def select(observation, context, stage):
        return stage.options.index(next(values))

    return RLAgent(select)


class DecisionBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configured = os.environ.get("SIMULATION_BRIDGE")
        executable = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
        cls.bridge = Path(configured).resolve(strict=True) if configured else target / "debug" / executable
        if not cls.bridge.is_file():
            raise unittest.SkipTest("Build simulation_bridge or set SIMULATION_BRIDGE.")

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.scenario = self.directory / "decision.toml"
        scenario = SCENARIO.read_text(encoding="utf-8")
        scenario = scenario.replace('rules_directory = ".."', f'rules_directory = "{ROOT.as_posix()}"')
        scenario = scenario.replace("nation_starting_gold = 3", "nation_starting_gold = 10")
        scenario = scenario.replace("warehouse_capacity = 500", "warehouse_capacity = 50000")
        scenario = scenario.replace("wood = 100, bread", "wood = 10000, bread")
        self.scenario.write_text(scenario, encoding="utf-8")

    def run_choices(self, adapter, nation, settlement, *, limit=4, journal=None):
        if adapter == "text":
            nation_agent = NationModelAgent(ScriptedText(nation))
            settlement_agent = SettlementModelAgent(ScriptedText(settlement))
        else:
            nation_agent = numeric_agent(nation)
            settlement_agent = numeric_agent(settlement)

        with DualRoleEnvironment(self.bridge, self.scenario, command_limit=limit) as environment:
            summary = EpisodeOrchestrator(
                environment, ASSIGNMENTS,
                nation_agents={"nation": nation_agent}, settlement_agents={"settlement": settlement_agent},
                journal=journal,
            ).run_episode()
        self.assertTrue(summary.completed, summary.failure)
        (turn,) = summary.turns
        return turn

    def test_text_and_numeric_submit_the_same_ordered_request_for_both_roles(self):
        nation = [subsidy(1, 2), subsidy(0, 1), STOP]
        settlement = [plantation(2), plantation(1), STOP]
        text = self.run_choices("text", nation, settlement)
        numeric = self.run_choices("numeric", nation, settlement)

        expected = TurnRequest(0, (
            NationDecision(0, ({**subsidy(1, 2), "resources": {}}, {**subsidy(0, 1), "resources": {}})),
        ), (
            SettlementDecision(1, (
                {"type": "construct", "building_type": "plantation", "position": {"x": 5, "y": 0}},
                {"type": "construct", "building_type": "plantation", "position": {"x": 4, "y": 0}},
            )),
        ))
        self.assertEqual(text.intent.request, expected)
        self.assertEqual(numeric.intent.request, expected)
        self.assertEqual(text.intent.request_bytes, numeric.intent.request_bytes)
        for turn in (text, numeric):
            results = (turn.result.nation_decisions[0].results, turn.result.settlement_decisions[0].results)
            self.assertEqual([[r["outcome"]["status"] for r in role] for role in results], [["applied"] * 2] * 2)

    def test_first_stop_abstains_in_both_roles(self):
        for adapter in ("text", "numeric"):
            with self.subTest(adapter=adapter):
                turn = self.run_choices(adapter, [STOP], [STOP])
                self.assertEqual(turn.intent.request, TurnRequest(0, (), ()))
                self.assertEqual([choice.status for choice in turn.intent.choices if choice.status != "unassigned"],
                                 ["abstain", "abstain"])

    def test_text_rejects_unavailable_building_site_and_a_site_reused_in_the_same_packet(self):
        unavailable = {"type": "construct", "building_type": "waterfront", "site": 1}
        for settlement in ([unavailable], [plantation(1), plantation(1)]):
            with self.subTest(settlement=settlement):
                turn = self.run_choices("text", [STOP], settlement)
                self.assertEqual(turn.intent.request.settlement_decisions, ())
                self.assertEqual(turn.intent.choices[-1].status, "invalid_output")

    def test_limit_rejection_leaves_both_roles_and_the_opening_unchanged(self):
        nation_action = {**subsidy(0, 1), "resources": {}}
        build = {"type": "construct", "building_type": "plantation", "position": {"x": 4, "y": 0}}
        good = TurnRequest(0, (NationDecision(0, (nation_action,)),), (SettlementDecision(1, (build,)),))
        too_many = (
            TurnRequest(0, (NationDecision(0, (nation_action, nation_action)),), good.settlement_decisions),
            TurnRequest(0, good.nation_decisions, (SettlementDecision(1, (build, build)),)),
        )
        with DualRoleEnvironment(self.bridge, self.scenario, command_limit=1) as environment:
            environment.reset()
            for request in too_many:
                with self.assertRaises(StepRejected) as rejection:
                    environment.step(request)
                self.assertEqual((rejection.exception.code, rejection.exception.turn), ("invalid_batch", 0))
            after_rejections = environment.step(good)
        with DualRoleEnvironment(self.bridge, self.scenario, command_limit=1) as independent:
            independent.reset()
            self.assertEqual(after_rejections, independent.step(good))

    def test_five_commands_reach_rust_and_the_configured_episode_replays(self):
        journal = EpisodeJournal(
            self.directory / "journal", binary_path=self.bridge, scenario_path=self.scenario,
            revision="decision-contract-test", assignments=ASSIGNMENTS,
        )
        nation = [subsidy(0, 1)] * 5
        settlement = [plantation(site) for site in range(5)]
        text = self.run_choices("text", nation, settlement, limit=5, journal=journal)
        numeric = self.run_choices("numeric", nation, settlement, limit=5)
        self.assertEqual(text.intent.request, numeric.intent.request)
        self.assertEqual(len(text.intent.request.nation_decisions[0].actions), 5)
        self.assertEqual(len(text.intent.request.settlement_decisions[0].actions), 5)
        for turn in (text, numeric):
            for decision in (*turn.result.nation_decisions, *turn.result.settlement_decisions):
                self.assertEqual([result["outcome"]["status"] for result in decision.results], ["applied"] * 5)
        report = EpisodeReplay(journal.artifact_path, binary_path=self.bridge).run()
        self.assertTrue(report.completed)
        self.assertEqual(report.confirmed_turns, 1)
