"""Cross-context targets, disjoint ART matching and checkpoint contracts."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.algorithms.td_falcon import Config, Mode, Scale, TDFalcon
from ml_brain.algorithms.td_falcon.partition import CONTEXTS, Partitioned
from ml_brain.episodes.transitions import CreditAssignment, Kind, Transition, training_batch


def state(name, x=.25):
    return tuple(float(k == name) for k in CONTEXTS) + (x,)


CFG = Config(len(CONTEXTS)+1, 1, epsilon_steps=3, state_vigilance=.75)
A, B = (.25,), (.75,)
COMMAND, SITE = state("command"), state("site")


class PartitionTests(unittest.TestCase):
    def test_local_matches_global_ids(self):
        model = Partitioned(CFG)
        model.learn(COMMAND, A, .9)
        self.assertFalse(model.recognizes_state(SITE))
        self.assertFalse(model.recognizes_state(state("command", .9)))
        self.assertEqual(model.predict_q(SITE, A), .5)
        model.learn(SITE, A, .1)
        self.assertEqual(model.learn_details(COMMAND, A, .9)[0], 0)
        self.assertEqual(model.learn_details(SITE, A, .1)[0], 1)
        self.assertEqual(model.inspect_action(SITE, A)[:3], (1, 1., 1.))
        self.assertLess(model.predict_q(SITE, A), model.predict_q(COMMAND, A))
        self.assertEqual(model.get_metrics()["categories_site"], 1)
        self.assertEqual(model.get_metrics()["activations"], 2)
        for malformed in (state("invalid"), (1.,)*len(COMMAND), (.5, .5)+COMMAND[2:]):
            with self.assertRaises(ValueError):
                model.score_actions(malformed, (A, B))

    def test_frozen_targets_across_contexts(self):
        model = Partitioned(CFG)
        scale = Scale(100)
        model.learn(SITE, A, 1.)
        first = Transition("e", 1, "settlement", 1, 0, COMMAND, None, SITE,
                           Kind.PARAMETER, 0., .5)
        last = replace(first, state=SITE, next_state=None, kind=Kind.TERMINAL,
                       reward=-1., discount=0., decision_index=1)

        def bootstrap(s):
            return scale.decode(max(model.score_actions(s, (A, B))))

        edges = (first, last)
        steps = training_batch(edges, bootstrap, CreditAssignment.ONE_STEP_TD)
        self.assertEqual([e.target for e in steps], [12.5, -1.])
        self.assertEqual([e.target for e in training_batch(edges, bootstrap)], [-1., -1.])
        for edge in steps:
            model.learn(edge.state, A, scale.encode(edge.target))
        self.assertGreater(model.predict_q(COMMAND, A), .5)
        self.assertLess(model.predict_q(SITE, A), .625)

    def test_reject_flat_and_partition_mismatch(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            for writer, reader in ((Partitioned, TDFalcon), (TDFalcon, Partitioned)):
                writer(CFG).save(path)
                with self.assertRaises(ValueError):
                    reader.load(path)

    def check_backend(self, backend):
        reference = Partitioned(CFG)
        model = Partitioned(replace(CFG, backend=backend))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            for step, name in enumerate(CONTEXTS * 2):
                s = state(name)
                for agent in (reference, model):
                    a = agent.select_action(s, (A, B))
                    agent.learn(s, a, step / 20)
                self.assertEqual(reference._nodes, model._nodes)
                self.assertEqual(reference.get_metrics(), model.get_metrics())
                if step == 5:
                    model.save(path)
                    model = Partitioned.load(path)
            frozen = deepcopy(model)
            frozen.mode = Mode.EVAL
            before = frozen.get_metrics()
            self.assertEqual(frozen.epsilon, 0.)
            frozen.select_index(COMMAND, (A, B))
            with self.assertRaises(RuntimeError):
                frozen.learn(COMMAND, A, 1.)
            self.assertEqual(before, frozen.get_metrics())
            model.save(path)
            imported = Partitioned.load(path, importing=True).fine_tune(CFG)
            self.assertEqual(imported._nodes, model._nodes)
            self.assertEqual(imported.epsilon, CFG.epsilon_start)
            self.assertEqual(imported.score_actions(SITE, (A, B)), model.score_actions(SITE, (A, B)))

    def test_python(self):
        self.check_backend("python")

    def test_cpu(self):
        try:
            import torch
        except ImportError:
            self.skipTest("PyTorch unavailable")
        self.check_backend("cpu")

    def test_cuda(self):
        try:
            import torch
        except ImportError:
            self.skipTest("PyTorch unavailable")
        if not torch.cuda.is_available():
            self.skipTest("CUDA unavailable")
        self.check_backend("cuda")
