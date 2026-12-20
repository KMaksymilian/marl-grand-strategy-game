"""Local MARL independent decisions, visibility, lifecycle and immutable evaluation."""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ml_brain.contracts import DecisionContract, SettlementDecision, TurnResponse, TurnState
from ml_brain.episodes.local_marl import (
    LocalMarlEnvironment, load_local_checkpoint, local_episode, local_train_run,
)
from ml_brain.episodes.training import Settings
from ml_brain.policies.local_td import LocalLearners, encode_action, encode_state


def town(sid, turn, owner=7, gold=500):
    report = None if not turn else dict(
        population_required={"Wood": 100, "Bread": 100},
        population_consumed={"Wood": 100, "Bread": 50},
        produced={"Wood": 200}, happiness={"demographics": {"opening_population": 100,
                                                             "grew": 0, "emigrated": 0}})
    return dict(settlement_id=sid, turn=turn, population=100, gold=gold, buildings=[], projects=[],
                workforce={"available": 50, "requested": 0}, inventory={"stored": {"Wood": 50}},
                needs_per_turn={"Wood": 100}, happiness=50, last_turn=report,
                nation={"nation_id": owner, "tax_rate": .1, "is_capital": False})


def state(turn, *, owner=7, horizon=3):
    towns = {1: town(1, turn, owner), 2: town(2, turn)}
    return TurnState(turn, horizon, turn == horizon,
                     {7: {"treasury": 1}, 8: {"treasury": 2}}, towns, (),
                     ("publish_market_offers",),
                     DecisionContract(3, 5, {}, {i: {"construct": [], "actions": {},
                                                     "construction_limits": {}} for i in towns}))


def packets(obs, ctx):
    return SettlementDecision(ctx.entity_id, ()), SettlementDecision(ctx.entity_id, (
        {"type": "publish_market_offers", "offers": [{"resource": "Wood", "side": "sell",
                                                        "units": 1, "price_per_unit": 1}]},))


def reply(next_state, changes=()):
    return TurnResponse(next_state, (), (), {"owner_changes": list(changes),
                                            "extinct_nation_ids": []})


class LocalMarlTests(TestCase):
    def setUp(self):
        self.settings = Settings(epsilon_start=0., epsilon_end=0.)
        self.engine = Mock()
        self.engine.reset.return_value = state(0)
        patcher = patch("ml_brain.episodes.local_marl.local_options", side_effect=packets)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_independent_actions_and_updates_and_visibility(self):
        env = LocalMarlEnvironment(self.engine, self.settings.calculator(), cutoff=1)
        active = env.reset(2026)
        original = encode_state(active[1])
        hidden = deepcopy(self.engine.reset.return_value)
        hidden.nation_observations[7]["treasury"] = 99999
        hidden.settlement_observations[2]["gold"] = 999999
        self.engine.reset.return_value = hidden
        changed = env.reset(2026)
        self.assertEqual(original, encode_state(changed[1]))
        self.assertEqual(active[1].options, changed[1].options)
        self.assertNotEqual(encode_state(active[2]), encode_state(changed[2]))
        bank = LocalLearners(self.settings)
        bank.begin_episode(99, train=True)
        for sid, d in changed.items():
            learner = bank._get(d.identity)
            for index, option in enumerate(d.options):
                learner.model.learn(encode_state(d), encode_action(d, option), float(index == sid - 1))
        chosen = bank.choose_batch(changed)
        self.assertEqual(chosen[1].actions, ())
        self.assertTrue(chosen[2].actions)
        self.engine.step.return_value = reply(state(1))
        transitions = env.step(chosen)
        self.assertEqual(self.engine.step.call_count, 1)
        request = self.engine.step.call_args.args[0]
        self.assertEqual(request.nation_decisions, ())
        self.assertEqual(request.settlement_decisions, (chosen[2],))
        self.assertTrue(all(t.truncated and not t.terminated and t.following is not None
                            for t in transitions.values()))
        before = {k: m.dump() for k, m in bank.models.items()}
        changes = bank.learn_batch(transitions)
        self.assertEqual(len(bank.models), 2)
        self.assertEqual([m.steps for m in bank.models.values()], [1, 1])
        self.assertTrue(all(bank.models[k].dump() != old for k, old in before.items()))
        self.assertAlmostEqual(transitions[1].info["n"], .625)
        self.assertTrue(all(row["delta"] is not None for row in changes.values()))

    def test_ownership_change_and_goal_provider_and_horizon(self):
        def goals(opening, response, closing, cut):
            return {1: ("wood" if closing.turn == 0 else "bread", 5-closing.turn)}
        env = LocalMarlEnvironment(self.engine, self.settings.calculator(), goal_provider=goals)
        first = env.reset(1)
        bank = LocalLearners(self.settings)
        bank.begin_episode(9, train=True)
        self.engine.step.side_effect = [
            reply(state(1, owner=8), [{"settlement_id": 1, "from_nation_id": 7, "to_nation_id": 8}]),
            reply(state(2, owner=8)), reply(state(3, owner=8))]
        self.assertEqual(first[1].goal, "wood")
        transition = env.step(bank.choose_batch(first))
        self.assertTrue(transition[1].terminated)
        self.assertIsNone(transition[1].following)
        self.assertEqual(transition[1].reason, "owner_changed")
        self.assertEqual(transition[1].info["reward"], 0.)
        bank.learn_batch(transition)
        self.assertEqual(env.active[1].identity, (1, 8, 1))
        self.assertEqual(env.active[1].goal, "bread")
        self.assertEqual(first[1].options, env.active[1].options)
        for _ in range(2):
            transition = env.step(bank.choose_batch(env.active))
            bank.learn_batch(transition)
        self.assertEqual(bank.models[(1, 7, 0)].steps, 1)
        self.assertEqual(bank.models[(1, 8, 1)].steps, 2)
        self.assertEqual(bank.models[(2, 7, 0)].steps, 3)
        self.assertEqual(transition[1].reason, "horizon")
        self.assertTrue(transition[1].terminated)
        self.assertEqual(env.active, {})
        restored = LocalLearners.load(self.settings, json.loads(json.dumps(bank.dump())))
        self.assertEqual(json.dumps(bank.dump(), sort_keys=True), json.dumps(restored.dump(), sort_keys=True))

    def test_rejection_does_not_mutate_or_reward_and_frozen_unseen(self):
        env = LocalMarlEnvironment(self.engine, self.settings.calculator())
        initial = env.reset(2)
        bank = LocalLearners(self.settings)
        bank.begin_episode(5, train=False)
        saved = bank.dump()
        selected = bank.choose_batch(initial)
        self.engine.step.side_effect = RuntimeError("no confirmed response")
        with self.assertRaises(RuntimeError):
            env.step(selected)
        self.assertEqual(env.state.turn, 0)
        self.assertEqual(bank.dump(), saved)
        with self.assertRaises(ValueError):
            env.step({1: selected[1]})
        self.assertEqual(self.engine.step.call_count, 1)


BRIDGE = os.environ.get("EVAL_BRIDGE")


@skipUnless(BRIDGE, "set EVAL_BRIDGE for real local train/frozen integration")
class LocalMarlIntegration(TestCase):
    def test_twenty_independent_models_checkpoint_and_frozen(self):
        settings = Settings(seed=1001, profile="faction-economy-v1", train_maps=(2114,))
        with TemporaryDirectory() as tmp:
            result = local_train_run(BRIDGE, tmp, settings, 1, cutoff=3)
            self.assertEqual((result["turns"], result["transitions"]), (3, 60))
            checkpoint = Path(tmp) / "checkpoint-1.json"
            restored, bank, _ = load_local_checkpoint(checkpoint, BRIDGE)
            self.assertEqual(len(bank.models), 20)
            self.assertTrue(all(m.steps == 3 and m.model.weights for m in bank.models.values()))
            before = bank.dump()
            frozen = local_episode(BRIDGE, 2119, 2026, 99, restored, bank, cutoff=3)
            self.assertEqual((frozen["turns"], frozen["transitions"]), (3, 60))
            self.assertEqual(before, bank.dump())
            with self.assertRaisesRegex(ValueError, "cutoff mismatch"):
                local_train_run(BRIDGE, tmp, settings, 1, resume=checkpoint, cutoff=4)
            with (Path(tmp) / "train-0.jsonl").open(encoding="utf-8") as file:
                traced_commands = sum(len(json.loads(line)["outcomes"]) for line in file)
            self.assertGreater(traced_commands, 0)
            self.assertEqual(sum(f["commands"] for f in result["factions"]), traced_commands)
            original = checkpoint.read_text(encoding="utf-8")
            damaged = json.loads(original)
            damaged["learners"]["models"].pop()
            checkpoint.write_text(json.dumps(damaged), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "incomplete local checkpoint"):
                load_local_checkpoint(checkpoint, BRIDGE)
            damaged = json.loads(original)
            damaged["learners"]["models"][0]["learner"]["steps"] = 0
            checkpoint.write_text(json.dumps(damaged), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid local model steps"):
                load_local_checkpoint(checkpoint, BRIDGE)
