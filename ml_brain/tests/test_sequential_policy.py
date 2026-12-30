"""Sequential selectors see only actor-local packet state and exact sparse domains."""

from dataclasses import replace
import json
import unittest

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.candidates import InvalidChoiceError
from ml_brain.encoding.rl.numeric import ACTION_TYPES
from ml_brain.policies.rl import replay_trace
from ml_brain.policies.sequential import build_packet, initial_state


class SequentialPolicyTest(unittest.TestCase):
    def setUp(self):
        self.obs = {"turn": 0, "nation_id": 7, "treasury": 5}
        self.context = DecisionContext(
            0, 7, "nation", ("subsidize",), 0, float("inf"),
            candidates={"subsidize": {"settlement_ids": [3], "gold_max": 5}},
        )
        self.subsidize = ACTION_TYPES.index("subsidize")

    def test_conditional_choices_replay_and_resource_reservations(self):
        indices = iter([self.subsidize, 2, self.subsidize, 1])
        choice, steps = build_packet(self.obs, self.context, 3, lambda _: next(indices))
        self.assertEqual(steps[0].state, initial_state(self.obs, self.context, 3))
        self.assertEqual([d.raw_value for d in steps], ["subsidize", 3, 3, "subsidize", 3, 2, "stop"])
        self.assertEqual([d.forced for d in steps], [False, True, False, False, True, False, True])
        self.assertTrue(steps[-1].stop)
        trace = tuple(d.action for d in steps)
        self.assertEqual(replay_trace(self.obs, self.context, trace), choice)
        for i, decision in enumerate(steps):
            self.assertEqual(decision.state.history, trace[:i])
        self.assertEqual(steps[2].state.head.valid_indices, range(5))
        self.assertEqual(steps[5].state.head.valid_indices, range(2))
        self.assertEqual(steps[5].state.remaining_commands, self.context.command_limit - 1)
        self.assertEqual(steps[5].state.remaining_turns, 3)
        choice["actions"][0]["gold"] = 0
        self.obs["treasury"] = 0
        self.context.candidates["subsidize"]["settlement_ids"].clear()
        self.assertEqual(json.loads(steps[5].state.commands[0])["gold"], 3)
        self.assertEqual(json.loads(steps[0].state.observation)["treasury"], 5)
        self.assertEqual(json.loads(steps[0].state.candidates)["subsidize"]["settlement_ids"], [3])

    def test_settlement_site_claim_filters_next_command(self):
        obs = {"turn": 0, "settlement_id": 7, "territory": [
            {"position": {"x": i, "y": 0}} for i in range(2)
        ]}
        context = DecisionContext(
            0, 7, "settlement", ("construct",), 0, float("inf"),
            candidates={"construct": [{"building_type": "hut", "sites": [0, 1]}], "construction_limits": []},
        )
        construct = ACTION_TYPES.index("construct")
        script = iter((construct, 1, construct))
        choice, steps = build_packet(obs, context, None, lambda _: next(script))
        self.assertEqual([step.raw_value for step in steps], ["construct", "hut", 1, "construct", "hut", 0, "stop"])
        self.assertEqual(steps[5].state.head.stage.options, (0,))
        self.assertTrue(steps[5].forced)
        self.assertEqual(choice, replay_trace(obs, context, tuple(d.action for d in steps)))

    def test_budget_rejects_unfinished_packet(self):
        with self.assertRaisesRegex(InvalidChoiceError, "budget"):
            build_packet(self.obs, self.context, 3, lambda _: self.subsidize, max_decisions=1)

    def test_masked_type_rejected(self):
        with self.assertRaises(InvalidChoiceError):
            build_packet(self.obs, self.context, None, lambda _: ACTION_TYPES.index("construct"))

    def test_voluntary_and_forced_stop(self):
        choice, (decision,) = build_packet(self.obs, self.context, None, lambda _: 0)
        self.assertEqual(choice, {"kind": "abstain"})
        self.assertTrue(decision.stop)
        self.assertFalse(decision.forced)
        context = replace(self.context, candidates={"subsidize": None})
        _, (decision,) = build_packet(self.obs, context, None, lambda _: self.fail("forced"))
        self.assertTrue(decision.forced and decision.stop)

    def test_limit_no_synthetic_stop_and_large_sparse_mask(self):
        maximum = 2**32 - 1
        context = replace(self.context, command_limit=1,
                          candidates={"subsidize": {"settlement_ids": [3], "gold_max": maximum}})
        script = iter((self.subsidize, maximum - 1))
        choice, steps = build_packet(dict(self.obs, treasury=maximum), context, 1, lambda _: next(script))
        self.assertEqual(steps[-1].state.head.valid_indices, range(maximum))
        self.assertFalse(steps[-1].stop)
        self.assertEqual(choice["actions"][0]["gold"], maximum)


if __name__ == "__main__":
    unittest.main()
