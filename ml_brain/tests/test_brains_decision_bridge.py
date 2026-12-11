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
    commands = iter(selections)
    selection = None
    item = 0

    def select(observation, context, stage):
        nonlocal selection, item
        if stage.parameter == "type":
            selection = next(commands)
            item = 0
        offers = selection.get("offers", ())
        units = selection.get("units", ()) if selection["type"] == "split_army" else ()
        if stage.parameter == "more":
            if item + 1 < len(offers or units):
                item += 1
                return stage.options.index("add")
            return stage.options.index("done")
        if offers and stage.parameter in offers[item]:
            return stage.options.index(offers[item][stage.parameter])
        if units and stage.parameter == "unit_index":
            return stage.options.index(units[item])
        return stage.options.index(selection[stage.parameter])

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

    def run_choices(self, adapter, nation, settlement, *, limit=4, journal=None, version=2):
        if adapter == "text":
            nation_agent = NationModelAgent(ScriptedText(nation))
            settlement_agent = SettlementModelAgent(ScriptedText(settlement))
        else:
            nation_agent = numeric_agent(nation)
            settlement_agent = numeric_agent(settlement)

        with DualRoleEnvironment(
            self.bridge, self.scenario, command_limit=limit, decision_contract_version=version,
        ) as environment:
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

    def test_v1_episode_replays_with_its_recorded_contract_version(self):
        journal = EpisodeJournal(
            self.directory / "v1-journal", binary_path=self.bridge, scenario_path=self.scenario,
            revision="decision-contract-v1-test", assignments=ASSIGNMENTS,
        )
        self.run_choices("text", [subsidy(0, 1), STOP], [plantation(2), STOP], journal=journal, version=1)
        report = EpisodeReplay(journal.artifact_path, binary_path=self.bridge).run()
        self.assertEqual(report.confirmed_turns, 1)

    def use_expanded_scenario(self, *, horizon=1, population=1000):
        scenario = (SCENARIO.parent / "reference-trade.toml").read_text(encoding="utf-8")
        scenario = scenario.split("[[opening_decisions]]", 1)[0].replace("turn_limit = 500", f"turn_limit = {horizon}")
        scenario = scenario.replace('rules_directory = ".."', f'rules_directory = "{ROOT.as_posix()}"')
        scenario = scenario.replace("population = 80", f"population = {population}")
        scenario = scenario.replace(
            "capital = { x = 0, y = 0 }", "capital = { x = 0, y = 0 }\nnation_starting_gold = 5000",
        )
        self.scenario.write_text(scenario, encoding="utf-8")

    def test_v2_actions_resolve_for_both_roles_and_apply_in_rust(self):
        self.use_expanded_scenario()
        nation = [
            {"type": "set_tax_rate", "rate_percent": 30},
            {"type": "enact_decree", "decree": "agricultural_decree"},
            {"type": "propose_treaty", "target": 1, "treaty": "trade_agreement"},
            {"type": "recruit_units", "settlement_id": 0, "unit": "levy", "units": 1},
        ]
        market_offer = {"resource": "Bread", "side": "sell", "units": 5, "price_per_unit": 2}
        caravan_offer = {"resource": "Grain", "side": "buy", "units": 10, "price_per_unit": 2}
        settlement = [
            {"type": "set_building_workers", "building_id": 1, "productivity_percent": 60},
            {"type": "publish_market_offers", **market_offer},
            {"type": "order_caravan", "receiver_id": 0, **caravan_offer},
            STOP,
        ]
        text = self.run_choices("text", nation, settlement)
        numeric = self.run_choices("numeric", nation, settlement)
        self.assertEqual(text.intent.request_bytes, numeric.intent.request_bytes)
        self.assertEqual(text.intent.request.nation_decisions[0].actions, (
            {"type": "set_tax_rate", "rate": 0.3}, *nation[1:],
        ))
        self.assertEqual(text.intent.request.settlement_decisions[0].actions, (
            {"type": "set_building_workers", "building_id": 1, "workers": 30},
            {"type": "publish_market_offers", "offers": [market_offer]},
            {"type": "order_caravan", "receiver_id": 0, "offers": [caravan_offer]},
        ))
        for turn in (text, numeric):
            for decision in (*turn.result.nation_decisions, *turn.result.settlement_decisions):
                self.assertTrue(all(result["outcome"]["status"] == "applied" for result in decision.results),
                                decision.results)

    def test_v2_rejects_tax_and_productivity_outside_the_steps(self):
        self.use_expanded_scenario()
        with DualRoleEnvironment(self.bridge, self.scenario, command_limit=4) as environment:
            contract = environment.reset().decision_contract
        tax = contract.nations[0]["actions"]["set_tax_rate"][0][0]
        productivity = contract.settlements[1]["actions"]["set_building_workers"][0][1]
        self.assertEqual(tax["values"], [0, 10, 20, 30, 40, 50])
        self.assertEqual(productivity["values"], [0, 20, 40, 60, 80, 100])
        turn = self.run_choices(
            "text", [{"type": "set_tax_rate", "rate_percent": 35}],
            [{"type": "set_building_workers", "building_id": 1, "productivity_percent": 30}],
        )
        self.assertEqual(turn.intent.request, TurnRequest(0, (), ()))
        self.assertEqual([choice.status for choice in turn.intent.choices if choice.status != "unassigned"],
                         ["invalid_output", "invalid_output"])

    def test_v2_publishes_multiple_offers_and_loads_multiple_offers_into_a_caravan(self):
        self.use_expanded_scenario()
        offers = [
            {"resource": "Bread", "side": "sell", "units": 5, "price_per_unit": 2},
            {"resource": "Grain", "side": "buy", "units": 10, "price_per_unit": 2},
        ]
        settlement = [
            {"type": "publish_market_offers", "offers": offers},
            {"type": "order_caravan", "receiver_id": 0, "offers": offers},
            STOP,
        ]
        text = self.run_choices("text", [STOP], settlement)
        numeric = self.run_choices("numeric", [STOP], settlement)
        self.assertEqual(text.intent.request_bytes, numeric.intent.request_bytes)
        self.assertEqual(text.intent.request.settlement_decisions[0].actions, tuple(settlement[:-1]))
        results = text.result.settlement_decisions[0].results
        self.assertEqual([result["outcome"]["status"] for result in results], ["applied", "applied"])

    def test_v2_splits_multiple_units_and_leaves_one_in_the_original_army(self):
        self.use_expanded_scenario(horizon=3, population=2000)
        split = {"type": "split_army", "army_id": 0, "units": [2, 0]}
        selection = [split, STOP]
        intents = []
        for agent in (NationModelAgent(ScriptedText(selection)), numeric_agent(selection)):
            with DualRoleEnvironment(self.bridge, self.scenario, command_limit=4) as environment:
                environment.reset()
                environment.step(TurnRequest(0, (NationDecision(0, ({
                    "type": "recruit_units", "settlement_id": 0, "unit": "levy", "units": 3,
                },)),), ()))
                opening = environment.step(TurnRequest(1, (), ())).state
                turn = EpisodeOrchestrator(
                    environment, AssignmentPolicy(nation={0: "nation"}),
                    nation_agents={"nation": agent}, settlement_agents={},
                ).run_turn(opening)
            self.assertEqual(turn.intent.request.nation_decisions[0].actions, (split,))
            self.assertEqual(turn.result.nation_decisions[0].results[0]["outcome"]["status"], "applied")
            armies = turn.result.state.nation_observations[0]["military"]["armies"]
            self.assertEqual([len(army["units"]) for army in armies], [1, 2])
            intents.append(turn.intent.request_bytes)
        self.assertEqual(*intents)

    def test_v2_caravan_sell_excludes_stock_reserved_for_standing_market_offers(self):
        self.use_expanded_scenario(horizon=2)
        offer = {"resource": "Wood", "side": "sell", "units": 100, "price_per_unit": 2}
        with DualRoleEnvironment(self.bridge, self.scenario, command_limit=4) as environment:
            environment.reset()
            result = environment.step(TurnRequest(0, (), (SettlementDecision(0, ({
                "type": "publish_market_offers", "offers": [offer],
            },)),)))
        rows = result.state.decision_contract.settlements[0]["actions"]["order_caravan"]
        for row in rows:
            fields = {domain["name"]: domain for domain in row}
            if "sell" in fields["side"]["values"]:
                self.assertNotIn("Wood", fields["resource"]["values"])
