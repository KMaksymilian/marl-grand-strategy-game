import io
import json
from pathlib import Path
import tempfile
import unittest

from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.training.batch_metrics import BatchMetrics
from ml_brain.training.rewards import RewardContext
from ml_brain.scripts.batch_report import PANELS, points, render


class BatchMetricsTest(unittest.TestCase):
    def setUp(self):
        model = TDFalcon(Config(1, 1))
        self.log = BatchMetrics(io.StringIO(), model, ("settlement", 1), False, .5)

    def test_components_and_stops(self):
        rewards = []
        for i in range(2):
            start = dict(population=100, happiness=50+i, gold=200)
            end = dict(start, happiness=51+i)
            feedback = self.log.reward(RewardContext("settlement", 1, start, start, end, (), False, False))
            rewards.append(feedback.value)
            self.log(dict(event="actor_turn", role="settlement", actor_id=1, period=0,
                          actions=[dict(type="build")]*i, commands=i, decisions=i+1,
                          forced=0, stops=1, fallbacks=0, invalid=0, voluntary=i+1,
                          raw_counts=[], policy_counts=[], reward=feedback.value,
                          components=dict(feedback.components)))
        result = self.log.summary()
        self.assertTrue(result["telescopes"])
        self.assertEqual(result["discounted_return"], rewards[0]+.5*rewards[1])
        self.assertEqual(result["empty_share"], .5)
        self.assertEqual(result["counts"]["stop_first"], 1)
        self.assertEqual(result["counts"]["stop_after"], 1)

    def test_confirmed_timeout_does_not_interrupt_sarsa(self):
        self.log(dict(event="actor_turn", role="settlement", actor_id=1, period=0,
                      credit_assignment="sarsa_lambda", status="timeout", actions=[],
                      commands=0, decisions=0, forced=0, stops=0, fallbacks=1, invalid=0,
                      voluntary=0, raw_counts=[], policy_counts=[], reward=1., components={}))
        self.assertEqual(self.log.counts["timeouts"], 1)
        self.assertEqual(self.log.series["reward"], [1.])

    def test_minimal_summary(self):
        self.log(dict(event="decision", index=0, categories=0))
        result = self.log.summary()
        self.assertEqual(result["counts"]["decision"], 1)
        self.assertEqual(result["q_histogram"], [])
        self.assertFalse(result["collisions"])

    def test_collisions(self):
        self.log.trace = True
        self.log(dict(event="decision", parameter="site", options=[0, 2, 3], duplicates=2))
        self.log(dict(event="decision", parameter="project_id", options=[1, 1], duplicates=1))
        result = self.log.summary()
        self.assertEqual(result["collisions"], {"site": 2, "project_id": 1})
        self.assertEqual(result["legal_duplicates"], {"project_id": 1})

    def test_report(self):
        rows = [dict(self.log.summary(), mode=mode, episode=1, welfare_end=value)
                for mode, value in (("train", 0), ("eval", .25), ("eval", .75))]
        self.assertEqual(points(rows, PANELS[2]), [(1, .5)])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"episodes.jsonl").write_text("\n".join(map(json.dumps, rows)))
            render([root])
            self.assertEqual((root/"curves.html").read_text().count("<section>"), 12)
