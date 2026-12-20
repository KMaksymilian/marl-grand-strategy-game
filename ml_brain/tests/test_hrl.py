"""Option timing and immutable V3 settlement/manager comparisons."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from ml_brain.episodes.hrl import (
    GoalCoordinator, MODES, compare_goals, hrl_train_run, load_hrl_checkpoint,
)
from ml_brain.episodes.training import Settings
from ml_brain.policies.hrl import (
    ManagerLearners, ManagerTransition, encode_goal, encode_nation, smdp_target,
)


def world(turn, *, alive=True, end=False):
    nation = dict(turn=turn, tax_rate=.1, treasury=5000, stock={"Wood": 1000},
                  capital_loss_turns=0, war_weariness=0, other_nations=[],
                  settlements=[dict(settlement_id=i, gold=30, population=10,
                                    free_capacity=300, under_attack=False) for i in (0, 1)])
    return SimpleNamespace(turn=turn, nation_observations={4: nation} if alive else {},
                           turn_limit=100, episode_ended=end)


def advance(coord, turn, *, alive=True, end=False, cut=False):
    closing = world(turn, alive=alive, end=end)
    response = SimpleNamespace(state=closing, lifecycle={"extinct_nation_ids": [] if alive else [4]})
    return coord(world(turn - 1), response, closing, cut)


class GoalTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(gamma=.5, alpha=1.)
        self.bank = ManagerLearners(self.settings)

    def coordinator(self, mode="learned", *, train=True):
        coord = GoalCoordinator(self.settings, self.bank, mode, 11, train=train)
        coord.calculator = lambda op, rsp, nid, p0: dict(
            coverage={"Wood": .8 if op.turn == 1 else .7}, reward=.4)
        coord(None, None, world(0), False)
        return coord

    def test_smdp_duration_and_terminal(self):
        for k in (1, 3, 5):
            rewards = [.2 * i for i in range(1, k + 1)]
            immediate = sum(.5 ** (i + 1) * r for i, r in enumerate(rewards))
            self.assertAlmostEqual(smdp_target(rewards, [], gamma=.5, terminal=True), immediate)
            self.assertAlmostEqual(smdp_target(rewards, [.1, .7], gamma=.5, terminal=False),
                                   immediate + .5 ** k * .7)
        with self.assertRaises(ValueError):
            smdp_target([], [], gamma=.5, terminal=True)

    def test_intervals_and_cutoff_preview(self):
        coord = self.coordinator()
        for t in range(1, 5):
            advance(coord, t)
            self.assertEqual(self.bank.models[4].steps, 0)
        first = advance(coord, 5)
        self.assertEqual(first[0], first[1])
        self.assertEqual(self.bank.models[4].steps, 1)
        advance(coord, 6)
        advance(coord, 7, cut=True)
        self.assertFalse(coord.active)
        self.assertEqual(self.bank.models[4].steps, 2)
        self.assertEqual([(s["duration"], s["reason"]) for s in coord.segments],
                         [(5, "interval"), (2, "cutoff")])
        self.assertAlmostEqual(coord.segments[-1]["target"], .4 * .75 + .5 * .25)
        coord(None, None, world(0), False)
        self.assertEqual(coord.segments, [])
        rng = self.bank.models[4].ties.getstate()
        for t in range(1, 6):
            advance(coord, t, cut=t == 5)
        self.assertEqual(self.bank.models[4].ties.getstate(), rng)
        self.assertEqual(len(coord.segments), 1)

    def test_elimination_and_horizon_pay_once(self):
        for alive in (False, True):
            coord = self.coordinator()
            self.assertEqual(advance(coord, 1, alive=alive, end=alive), {})
            self.assertFalse(coord.active)
            self.assertEqual(len(coord.segments), 1)
            self.assertEqual(coord.segments[0]["reason"], "horizon" if alive else "eliminated")
            self.assertAlmostEqual(coord.segments[0]["target"], .2)

    def test_goal_timing_visibility_and_freeze(self):
        coord = self.coordinator("fixed-wood")
        self.assertEqual(advance(coord, 1), {0: ("wood", 4), 1: ("wood", 4)})
        self.assertEqual(advance(coord, 2, cut=True)[0], ("wood", 3))
        self.assertEqual(coord.segments[0]["time_to_goal"], 2)
        self.assertEqual(self.bank.models, {})
        advance(self.coordinator(), 1, end=True)
        snapshot = self.bank.dump()
        for mode in MODES:
            coord = self.coordinator(mode, train=False)
            advance(coord, 1, cut=True)
            self.assertEqual(self.bank.dump(), snapshot)
        state = encode_nation(world(0).nation_observations[4], 100, 20)
        tr = ManagerTransition(4, state, encode_goal("bread"), .5, (.4,), state, False)
        self.bank.begin_episode(89, train=True)
        with self.assertRaises(ValueError):
            self.bank.learn_batch([tr, tr])
        self.assertEqual(self.bank.dump(), snapshot)


@unittest.skipUnless(os.environ.get("EVAL_BRIDGE"), "set EVAL_BRIDGE to the release bridge")
class HierarchyIntegration(unittest.TestCase):
    def test_v3_resume_and_paired_frozen_modes(self):
        binary = Path(os.environ["EVAL_BRIDGE"])
        settings = Settings(seed=1001, profile="faction-economy-v1", train_maps=(2114, 2118),
                            train_world_seed=None)
        with TemporaryDirectory() as folder:
            out = Path(folder)
            result = hrl_train_run(binary, out, settings, 1, cutoff=6)
            self.assertEqual(result["manager_steps"], 10)
            self.assertEqual(result["transitions"], 120)
            checkpoint = out / "checkpoint-1.json"
            with self.assertRaises(ValueError):
                hrl_train_run(binary, out, settings, 1, resume=checkpoint, cutoff=5)
            second = hrl_train_run(binary, out, settings, 1, resume=checkpoint, cutoff=6)
            self.assertEqual(second["manager_steps"], 20)
            saved, towns, managers, history, mode, limit = load_hrl_checkpoint(out / "checkpoint-2.json", binary)
            self.assertEqual((saved, len(history), mode, limit), (settings, 2, "learned", 6))
            self.assertEqual((len(towns.models), len(managers.models)), (20, 5))
            before = towns.dump(), managers.dump()
            rows = compare_goals(binary, out, 2119, 2026, 99, saved, towns, managers, cutoff=2)
            self.assertEqual(set(rows), set(MODES))
            self.assertEqual(before, (towns.dump(), managers.dump()))
            self.assertEqual(len({r["map_hash"] for r in rows.values()}), 1)
            self.assertEqual({r["transitions"] for r in rows.values()}, {40})
            self.assertEqual({r["first_turn_packets"] for r in rows.values()}, {20})
            self.assertEqual(rows["none"]["targeted_segments"], 0)
            self.assertEqual(rows["fixed-bread"]["targeted_segments"], 5)
            original = checkpoint.read_text(encoding="utf-8")
            for level in ("locals", "managers"):
                damaged = json.loads(original)
                damaged[level]["models"].pop()
                checkpoint.write_text(json.dumps(damaged), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "incomplete hierarchical"):
                    load_hrl_checkpoint(checkpoint, binary)
            bad = json.loads(original)
            bad["managers"]["models"][0]["learner"]["model"]["config"]["q_init"] = .9
            checkpoint.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_hrl_checkpoint(checkpoint, binary)
