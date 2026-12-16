import json
import unittest

from ml_brain.policies.td_falcon import Falcon, Learner, complement, td_update


class TestFalcon(unittest.TestCase):
    def test_art_reset_and_read_only(self):
        # Tan 2007 §2 eqs 1–4, fixed per-channel vigilance.
        model = Falcon(vigilance=(.8, .8, .9))
        self.assertEqual(complement([.25]).tolist(), [.25, .75])
        model.learn([0], [1], .75)
        model.learn([.1], [1], .7)
        self.assertEqual(len(model.weights), 1)
        self.assertAlmostEqual(model.predict([0], [1]), .725)
        model.learn([0], [1], .1)
        self.assertEqual(model.search([0], [1], .1), 1)
        before = model.dump()
        self.assertEqual(model.predict([1], [0]), .5)
        self.assertEqual(model.dump(), before)
        with self.assertRaises(ValueError):
            model.learn([float("nan")], [0], .3)

    def test_off_policy_table_and_terminal(self):
        table = {"chosen": .2, "other": .8, "illegal": .99}
        legal = [table[k] for k in ("chosen", "other")]
        expected = .5 + .1 * (.05 + .95 * max(legal) - .5)
        self.assertAlmostEqual(td_update(.5, 1, legal, terminal=False), .531)
        self.assertAlmostEqual(expected, .531)
        self.assertNotEqual(td_update(.5, 1, [.2], terminal=False), expected)
        self.assertAlmostEqual(td_update(.5, 1, [], terminal=True), .455)
        self.assertAlmostEqual(td_update(.5, 1, legal, terminal=False, bounded=True), .5155)
        # Historical unscaled Tan 2007 eq 10 on this example.
        self.assertAlmostEqual(.5 + .1 * (1 + .95 * .8 - .5) * .5, .563)
        with self.assertRaises(ValueError):
            td_update(1, 1, [], terminal=True, gamma=1)

    def test_bandit_delayed_reward_and_isolation(self):
        a, b = Learner(1, 2), Learner(1, 2)
        m = a.model
        for _ in range(100):
            for move in (0, 1):
                q = m.predict([1], [move])
                m.learn([1], [move], td_update(q, move, [], terminal=True, gamma=.5))
                q = m.predict([0], [move])
                following = [m.predict([1], [move])]
                m.learn([0], [move], td_update(q, 0, following, terminal=False, gamma=.5))
        self.assertAlmostEqual(m.predict([1], [1]), .5, places=3)
        self.assertAlmostEqual(m.predict([0], [1]), .25, places=3)
        self.assertLess(m.predict([0], [0]), .001)
        self.assertEqual(a.choose([m.predict([0], [i]) for i in range(2)], 0), 1)
        self.assertFalse(b.model.weights)
        restored = Learner.load(json.loads(json.dumps(a.dump())))
        for _ in range(50):
            self.assertEqual(a.choose([0, 0], .5), restored.choose([0, 0], .5))
