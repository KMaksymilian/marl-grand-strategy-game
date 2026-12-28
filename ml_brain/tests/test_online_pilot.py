"""Cross the actual bridge with both credit strategies and a persisted model."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.contracts import DecisionContext
from ml_brain.environment import DualRoleEnvironment
from ml_brain.episodes.sequential import Controller, DemoAgent, _start, run_episode
from ml_brain.policies.encoding import Encoder
from ml_brain.policies.rl import replay_trace
from ml_brain.policies.sequential import DomainConfig
from ml_brain.policies.td_online import TDFalconLearner
from ml_brain.scripts.td_falcon_online import arguments, run


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class PilotTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def pilot(self, name, *args):
        path = self.root / name
        result = run(arguments(["--diagnostics", "trace", "--output", str(path), "--turns", "6", "--scenario",
                                "scenarios/ml-brains-evaluation.toml", *map(str, args)]))
        events = [json.loads(line) for line in (path / "events.jsonl").read_text().splitlines()]
        return result, events

    def test_sarsa_truncation_and_contract(self):
        path = self.root / "trace.json"
        result, events = self.pilot("short", "--save", path, "--turns", 2,
                                    "--gamma-environment", .93, "--lambda-environment", .7,
                                    "--lambda-internal", .9, "--trace-horizon-turns", 5)
        self.assertEqual(result["reason"], "truncated")
        self.assertEqual(result["contract"]["credit_assignment"], "sarsa_lambda")
        self.assertEqual(result["contract"]["traces"], {
            "lambda_environment": .7, "lambda_internal": .9, "trace_horizon_turns": 5})
        self.assertEqual(result["counts"]["voluntary"], result["final"]["updates"])
        self.assertEqual(result["final"]["choices"], result["counts"]["voluntary"] + 1)
        self.assertEqual([e for e in events if e["event"] == "update"][-1]["kind"], "truncated")
        with self.assertRaisesRegex(ValueError, "traces"):
            self.pilot("changed", "--load", path, "--gamma-environment", .93)

    def test_sarsa_shared_model_serial_replay(self):
        args = arguments([])
        domains = DomainConfig()

        def replay():
            with DualRoleEnvironment(args.bridge, "scenarios/ml-brains-evaluation.toml",
                                     command_limit=3) as env:
                state = env.reset(7)
                enc = Encoder(_start(state, ("settlement", 0), domains))
                model = TDFalcon(Config(enc.state_dim, enc.action_dim, seed=3))
                learners = {i: TDFalconLearner(model, enc) for i in state.settlement_observations}
                self.assertEqual(len(learners), 2)

                def resolve(actor, period):
                    return Controller(learners[actor[1]] if actor[0] == "settlement" else DemoAgent())

                report = run_episode(env, max_turns=2, domains=domains, resolve=resolve)
                self.assertEqual(report.reason, "truncated")
                self.assertFalse(report.incomplete_bootstrap)
                for i, learner in learners.items():
                    self.assertFalse(learner.eligibility.paths)
                    self.assertEqual(learner.observed, len(report.trajectories["settlement", i]))
                self.assertGreater(model.get_metrics()["updates"], 0)
                return model._nodes, model.get_metrics(), report.trajectories

        self.assertEqual(replay(), replay())

    def test_confirmed_online_updates(self):
        for strategy in ("turn_return", "one_step_td"):
            result, events = self.pilot(strategy, "--credit-assignment", strategy)
            self.assertEqual(result["reason"], "terminated")
            self.assertEqual(result["counts"]["actor_turn"], 6)
            self.assertGreater(result["counts"]["stops"], 0)
            self.assertEqual(result["counts"]["voluntary"], result["final"]["updates"])
            self.assertLess(events[1]["reward"], 0)
            packet = []
            for event in events:
                if event["event"] != "turn":
                    packet.append(event)
                    continue
                actor, = [e for e in packet if e["event"] == "actor_turn"]
                self.assertEqual(len(actor["actions"]), len(actor["results"]))
                self.assertEqual([a["type"] for a in actor["actions"]],
                                 [r["kind"] for r in actor["results"]])
                decisions = [e for e in packet if e["event"] == "decision"]
                self.assertEqual(decisions[0]["categories"], event["before"])
                for d in decisions:
                    self.assertIn(d["index"], d["indices"])
                updates = [e for e in packet if e["event"] == "update"]
                boot = [e["bootstrap"] for e in packet if e["event"] == "bootstrap"]
                expected = actor["reward"] + .99 * (boot[-1] if event["turn"] < 5 else 0)
                for i, u in enumerate(updates):
                    self.assertGreater(packet.index(u), packet.index(actor))
                    target = expected if not i or strategy == "turn_return" else boot[len(updates)-1-i]
                    self.assertAlmostEqual(u["target"], target)
                    self.assertAlmostEqual(u["encoded_target"], .5 + target / 200)
                packet.clear()

    def test_resume_freeze_and_diagnostics(self):
        model = self.root / "train.json"
        train, _ = self.pilot("train", "--save", model)
        light, _ = self.pilot("light", "--diagnostics", "light")
        self.assertEqual(train["digest"], light["digest"])
        self.assertEqual(train["final"], light["final"])
        frozen = self.root / "eval.json"
        evaluation, _ = self.pilot("eval", "--mode", "eval", "--load", model, "--save", frozen)
        self.assertNotIn("update", evaluation["counts"])
        a, b = [json.loads(path.read_text()) for path in (model, frozen)]
        for field in ("nodes", "rng", "updates", "choices", "config"):
            self.assertEqual(a[field], b[field])
        resume, _ = self.pilot("resume", "--load", model)
        self.assertEqual(resume["initial"], train["final"])
        self.assertGreater(resume["final"]["updates"], train["final"]["updates"])
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self.pilot("bad", "--load", model, "--scale", "50")


    def test_contract_and_explicit_import(self):
        path = self.root / "one.json"
        train, _ = self.pilot("one", "--credit-assignment", "one_step_td", "--save", path)
        with self.assertRaisesRegex(ValueError, "credit_assignment"):
            self.pilot("implicit", "--load", path)
        for option, value in [("gamma-turn", ".3"), ("gamma-internal", ".2"), ("bins", "8"),
                              ("profile", "detailed"), ("alpha-td", ".4"), ("epsilon", ".1"),
                              ("policy-seed", "22"), ("state-vigilance", ".9")]:
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "incompatible"):
                self.pilot("invalid", "--mode", "eval", "--load", path,
                           "--credit-assignment", "one_step_td", "--" + option, value)
        imported, _ = self.pilot("new", "--load", path, "--fine-tune", "--epsilon", ".1")
        self.assertEqual(imported["initial"]["categories"], train["final"]["categories"])
        self.assertEqual(imported["initial"]["choices"], 0)
        self.assertEqual(imported["initial"]["epsilon"], .1)
        with self.assertRaisesRegex(ValueError, "scale"):
            self.pilot("bad", "--load", path, "--fine-tune", "--scale", "50")
        Path(str(path) + ".meta.json").write_text('{"scale":100}')
        with self.assertRaisesRegex(ValueError, "legacy"):
            self.pilot("bad", "--load", path)

    def test_replay_one_real_packet(self):
        args = arguments([])
        actor = ("settlement", 0)
        domains = DomainConfig()
        events = []
        with DualRoleEnvironment(args.bridge, args.scenario, command_limit=3) as env:
            turn = env.reset(7)
            enc = Encoder(_start(turn, actor, domains))
            model = TDFalcon(Config(enc.state_dim, enc.action_dim, seed=3,
                                    epsilon_start=1., epsilon_end=1.))
            learner = TDFalconLearner(model, enc)
            report = run_episode(env, max_turns=1, domains=domains, emit=events.append,
                                 resolve=lambda key, _: Controller(learner if key == actor else DemoAgent()))
        contract = turn.decision_contract
        ctx = DecisionContext(turn.turn, 0, "settlement", turn.settlement_action_types,
                              0, float("inf"), 3, contract.settlements[0], contract.version)
        steps = report.trajectories[actor]
        replay = replay_trace(turn.settlement_observations[0], ctx, tuple(s.action for s in steps),
                              domains=domains)
        confirmed, = [e for e in events if (e.get("role"), e.get("actor_id")) == actor]
        self.assertTrue(confirmed["actions"])
        self.assertEqual(list(replay["actions"]), confirmed["actions"])
        self.assertEqual(list(map(json.loads, steps[-1].results)), confirmed["results"])
