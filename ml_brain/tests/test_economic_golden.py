"""Compare complete Rust-backed packet vectors to the d75fd18 reference."""
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.connection.contracts import DecisionContext, SettlementDecision, TurnRequest
from ml_brain.policies.sequential import build_packet
from ml_brain.training.batch import Plan, encoder_for, environment, training_domains
from ml_brain.encoding.rl.numeric import _scale
from ml_brain.tests.test_online_runner import BRIDGE


FIXTURE = Path(__file__).with_name("fixtures") / "economic-v2-d75fd18.json.gz"


def capture():
    plan = Plan()
    domains = training_domains(plan.bins)
    cases = {}
    with environment(plan) as env:
        for command in ("set_storage_order", "set_building_workers", "set_building_recipe",
                        "construct", "order_caravan", "publish_market_offers"):
            turn = env.reset(42)
            obs = turn.settlement_observations[0]
            encoder = encoder_for(plan, turn)
            contract = turn.decision_contract
            context = DecisionContext(turn.turn, 0, "settlement", turn.settlement_action_types,
                                      0, float("inf"), 3, contract.settlements[0], contract.version)

            def select(state):
                stage = state.head.stage
                position = 0
                if stage.parameter == "type":
                    position = stage.options.index("stop" if state.commands else command)
                elif stage.parameter == "more":
                    position = stage.options.index("done")
                return state.head.valid_indices[position]

            choice, decisions = build_packet(obs, context, 3, select, domains=domains, forecast=env.forecast)
            rows = []
            for decision in decisions:
                state = decision.state
                rows.append(dict(parameter=state.head.stage.parameter, options=list(state.head.stage.options),
                                 indices=list(state.head.valid_indices), selected=decision.action.index,
                                 state=encoder.state(state), actions=encoder.legal(state)))
            result = env.step(TurnRequest(turn.turn, (), (SettlementDecision(0, choice["actions"]),)))
            cases[command] = dict(observation=obs, rows=rows, commands=choice["actions"],
                                  results=result.settlement_decisions[0].results)
    return json.loads(json.dumps(cases))


@unittest.skipUnless(BRIDGE.is_file(), "Build simulation_bridge")
class GoldenPackets(unittest.TestCase):
    def test_packets(self):
        with gzip.open(FIXTURE, "rt", encoding="utf8") as stream:
            expected = json.load(stream)
        for command, actual in capture().items():
            with self.subTest(command=command):
                reference = expected["packets"][command]
                # The reference predates the public trade-partner tariff field.
                for partner in reference["observation"]["trade_partners"]:
                    partner["tariff_rate"] = 0.2
                if command == "construct":
                    # The baseline counted the already occupied plantation tile.
                    for row in reference["rows"]:
                        if row["parameter"] in ("site", "building_type"):
                            site = row["parameter"] == "site"
                            for action in row["actions"]:
                                column = 130 if site else 150
                                self.assertEqual(action[column], _scale(5 if site else 6))
                                action[column] = _scale(4 if site else 5)
                self.assertEqual(actual, reference)

    def test_training(self):
        with gzip.open(FIXTURE, "rt", encoding="utf8") as stream:
            reference = json.load(stream)
        plan = reference["plan"]
        del plan["profile"], plan["credit_assignment"]
        with TemporaryDirectory() as temp:
            config = Path(temp) / "config.json"
            config.write_text(json.dumps(plan))
            root = Path(temp) / "train"
            subprocess.run([sys.executable, "-m", "ml_brain.scripts.batch", "train",
                            root, "--config", config], check=True, env=os.environ.copy())
            for row, expected in zip(map(json.loads, (root / "episodes.jsonl").read_text().splitlines()),
                                     reference["episodes"], strict=True):
                expected["final"].update(capacity_rejections=0, replacements=0)
                self.assertEqual({key: row[key] for key in expected}, expected)
            for n, expected_updates in enumerate(reference["updates"], 1):
                events = (root / f"train-{n}.jsonl").read_text().splitlines()
                updates = [{key: value for key, value in row.items() if not key.endswith("_ns")}
                           for row in map(json.loads, events) if row["event"] == "update"]
                self.assertEqual(updates, expected_updates)
            actual = json.loads((root / "cp-2/model.json").read_text())
            expected = reference["checkpoint"]
            for node, column, count in ((14, 150, 6), (15, 130, 5)):
                action = expected["nodes"][node]["action"]
                self.assertEqual(action[column], _scale(count))
                action[column] = _scale(count - 1)
                action[column + len(action) // 2] = 1 - action[column]
            expected["config"]["max_categories"] = None
            expected["capacity_rejections"] = 0
            del actual["digest"], expected["digest"]
            self.assertEqual(actual, expected)
